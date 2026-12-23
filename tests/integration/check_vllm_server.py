"""The vLLM manager with a synthetic hub and engine. No model or GPU is used."""

import asyncio
import hashlib
import json
import os
import signal
import socket
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "synthetic-hub-token"
REVISION = "d" * 40
PRIVATE = "private engine text"
WEIGHTS = bytes(range(256)) * 65536
CONFIG = b'{"model_type":"synthetic"}'

LAUNCH = """
import sys
sys.path.insert(0, sys.argv[1])
import server
server.ORIGIN, server.PORT, server.ENGINE_PORT = sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
server.ENGINE = f"http://127.0.0.1:{server.ENGINE_PORT}"
server.COMMAND = [sys.executable, "-c", sys.argv[5]]
server.main()
"""

ENGINE = """
import json, os, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
args = sys.argv[1:]
option = lambda name: args[args.index(name) + 1]
model = option("--served-model-name")
assert option("--host") == "127.0.0.1" and option("--load-format") == "safetensors"
assert "--no-trust-remote-code" in args and "HF_TOKEN" not in os.environ
assert os.environ["HF_HUB_OFFLINE"] == "1" and os.path.isfile(args[0] + "/config.json")
if model == "lab/crash":
    sys.exit(3)
class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body, kind="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *_): pass
    def do_GET(self): self.reply(200, b"{}")
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert body["model"] == model and self.path == "/v1/chat/completions"
        text = body["messages"][-1]["content"]
        if text == "fail":
            return self.reply(400, b"private engine text")
        if text == "exit":
            os._exit(4)
        if body.get("stream"):
            return self.reply(200, b"data: [DONE]\\n\\n", "text/event-stream")
        content = "" if model == "lab/mute" else "OK"
        self.reply(200, json.dumps({"choices": [{"message": {"content": content}}]}).encode())
ThreadingHTTPServer(("127.0.0.1", int(option("--port"))), Handler).serve_forever()
"""


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Hub:
    def __init__(self):
        self.ranges, self.errors, self.mode = [], [], "ok"

    async def serve(self, reader, writer):
        try:
            head = (await reader.readuntil(b"\r\n\r\n")).decode()
            method, target, _ = head.split("\r\n")[0].split()
            fields = {
                k.lower(): v
                for k, _, v in (row.partition(": ") for row in head.split("\r\n")[1:])
            }
            assert fields["authorization"] == f"Bearer {TOKEN}"
            name = target.rsplit("/", 1)[1]
            assert f"/resolve/{REVISION}/" in target
            data = WEIGHTS if name == "model.safetensors" else CONFIG
            status, extra = 200, ""
            if self.mode == "denied":
                status, data = 403, b"{}"
            elif self.mode == "redirect":
                status, extra, data = 302, "Location: http://127.0.0.1:9/x\r\n", b""
            elif "range" in fields:
                start = int(fields["range"].removeprefix("bytes=").removesuffix("-"))
                self.ranges.append(start)
                status, data = 206, data[start:]
            size = len(data)
            if self.mode == "cut" and name == "model.safetensors":
                data = data[: size // 2]
            if self.mode == "swapped" and name == "model.safetensors":
                data = b"x" * size
            writer.write(
                f"HTTP/1.1 {status} T\r\nContent-Length: {size}\r\n{extra}"
                "Connection: close\r\n\r\n".encode()
                + (data if method == "GET" else b"")
            )
            await writer.drain()
        except (AssertionError, KeyError, ValueError) as exc:
            self.errors.append(exc)
        except ConnectionError:
            pass
        finally:
            writer.close()


def package(repository, **changes):
    blob = hashlib.sha1(b"blob %d\0" % len(CONFIG) + CONFIG, usedforsecurity=False)
    return {
        "repository": repository,
        "revision": REVISION,
        "files": [
            {
                "name": "model.safetensors",
                "size": len(WEIGHTS),
                "sha256": hashlib.sha256(WEIGHTS).hexdigest(),
            },
            {"name": "config.json", "size": len(CONFIG), "blob": blob.hexdigest()},
        ],
        **changes,
    }


async def check(client, hub, models):
    async def post(path, body, status, error=None):
        response = await client.post(path, json=body)
        assert response.status_code == status, (path, response.text)
        assert PRIVATE not in response.text
        if error:
            assert response.json() == {"error": error}
        return response

    async def install(body):
        response = await post("/install", body, 200)
        return [json.loads(row) for row in response.text.splitlines()][-1]

    async def state(*expected):
        async with asyncio.timeout(30):
            while True:
                view = (await client.get("/state")).json()
                if view["state"] != "starting":
                    assert (view["state"], view["error"]) == expected, view
                    return view
                await asyncio.sleep(0.1)

    async def served():
        response = await client.get("/v1/models")
        assert response.status_code == 200
        return [row["id"] for row in response.json()["data"]]

    view = await state("stopped", None)
    assert await served() == []
    assert view["access_token"] is True and view["models"] == []
    assert 0 < view["free_memory_bytes"] < view["memory_bytes"]
    assert TOKEN not in json.dumps(view)

    access = {"repository": "lab/good", "revision": REVISION}
    for mode, status in (("ok", "granted"), ("denied", "denied")):
        hub.mode = mode
        assert (await post("/access", access, 200)).json() == {"status": status}

    # Nothing outside the reviewed list can be written.
    good = package("lab/good")
    for change in (
        {"repository": "../good"},
        {"repository": "lab/.."},
        {"revision": "main"},
        {"files": []},
        {"files": [good["files"][0]] * 2},
        *(
            {"files": [{**good["files"][0], **field}]}
            for field in (
                {"name": "../model.safetensors"},
                {"name": "modeling.py"},
                {"name": "pytorch_model.bin"},
                {"sha256": "x"},
                {"sha256": None},
                {"size": -1},
            )
        ),
    ):
        await post("/install", {**good, **change}, 422, "invalid_request")

    for mode, error in (
        ("denied", "license_approval_required"),
        ("redirect", "unexpected_content"),
        ("swapped", "unexpected_content"),
        ("cut", "hub_unavailable"),
    ):
        hub.mode = mode
        assert await install(good) == {"error": error}, mode
        assert (await state("stopped", None))["models"] == []
    await post("/start", {**access, "memory_bytes": 1}, 404, "not_installed")
    # The interrupted download continues from the bytes already on disk.
    hub.mode = "ok"
    assert await install(good) == {"status": "success"}
    assert hub.ranges and 0 < hub.ranges[-1] < len(WEIGHTS)
    assert (models / "lab--good/model.safetensors").read_bytes() == WEIGHTS
    for name in ("lab/mute", "lab/crash"):
        assert await install(package(name)) == {"status": "success"}

    chat = {"model": "lab/good", "messages": [{"role": "user", "content": "hi"}]}
    await post("/v1/chat/completions", chat, 503, "not_running")
    await post(
        "/start", {**access, "memory_bytes": 1 << 60}, 409, "insufficient_memory"
    )
    for name, error in (("lab/mute", "trial_failed"), ("lab/crash", "start_failed")):
        await post("/start", {"repository": name, "memory_bytes": 1}, 202)
        await post("/start", {"repository": name, "memory_bytes": 1}, 409, "busy")
        await state("failed", error)
        assert await served() == []

    await post("/start", {**access, "memory_bytes": 1}, 202)
    await state("running", None)
    assert await served() == ["lab/good"]
    await post("/install", good, 409, "busy")
    reply = await post("/v1/chat/completions", chat, 200)
    assert reply.json()["choices"][0]["message"]["content"] == "OK"
    streamed = await post("/v1/chat/completions", {**chat, "stream": True}, 200)
    assert streamed.headers["content-type"].startswith("text/event-stream")
    image = [{"type": "image_url", "image_url": {"url": "http://127.0.0.1/"}}]
    for change, status, error in (
        ({"messages": [{"role": "user", "content": image}]}, 422, "invalid_request"),
        ({"extra_body": {}}, 422, "invalid_request"),
        ({"model": "lab/mute"}, 404, "model_not_loaded"),
        ({"messages": [{"role": "user", "content": "fail"}]}, 502, "engine_error"),
    ):
        await post("/v1/chat/completions", {**chat, **change}, status, error)
    for path in ("/health", "/tokenize", "/sleep", "/invocations"):
        assert (await client.post(path)).status_code == 404

    exits = {**chat, "messages": [{"role": "user", "content": "exit"}]}
    await post("/v1/chat/completions", exits, 502, "engine_error")
    await asyncio.sleep(0.5)
    await state("failed", "engine_stopped")
    assert await served() == []
    await post("/start", {**access, "memory_bytes": 1}, 202)
    await state("running", None)
    await post("/stop", {}, 200)
    await state("stopped", None)
    # Leave an engine running. The manager must end it on shutdown.
    await post("/start", {**access, "memory_bytes": 1}, 202)
    await state("running", None)


async def main():
    hub, port, engine = Hub(), free_port(), free_port()
    listener = await asyncio.start_server(hub.serve, "127.0.0.1", 0)
    origin = f"http://127.0.0.1:{listener.sockets[0].getsockname()[1]}"
    with TemporaryDirectory(prefix="babilus-vllm-") as temp:
        async with listener:
            manager = await asyncio.create_subprocess_exec(
                *(sys.executable, "-c", LAUNCH, str(ROOT / "deploy/vllm"), origin),
                *(str(port), str(engine), ENGINE),
                env={
                    "PATH": os.defpath,
                    "HF_TOKEN": TOKEN,
                    "VLLM_MODELS_DIR": temp,
                    "PYTHONDONTWRITEBYTECODE": "1",
                },
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                base = f"http://127.0.0.1:{port}"
                async with httpx.AsyncClient(
                    base_url=base, trust_env=False, timeout=30
                ) as client:
                    async with asyncio.timeout(20):
                        while True:
                            try:
                                await client.get("/state")
                                break
                            except httpx.TransportError:
                                await asyncio.sleep(0.1)
                    await check(client, hub, Path(temp))
            finally:
                if manager.returncode is None:
                    manager.send_signal(signal.SIGTERM)
                await asyncio.wait_for(manager.wait(), 30)
            with socket.socket() as probe:
                assert probe.connect_ex(("127.0.0.1", engine)), "engine survived"
    assert not hub.errors, hub.errors
    print("vLLM manager: downloads, trial, chat, refusals and shutdown OK")


if __name__ == "__main__":
    asyncio.run(main())
