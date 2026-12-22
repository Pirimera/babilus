"""Search, compatibility and downloads with a synthetic hub and local engine."""

import asyncio
import json
from urllib.parse import parse_qs, unquote

from tests.contract.client import ContractClient
from tests.fixtures.fixture import HIDDEN, encode
from tests.parity.environment import ROLES, gateways

GIB = 1 << 30
BASE = "/v1/admin/hub"
SMALL, LARGE, PROJECTOR = "a" * 64, "b" * 64, "c" * 64
REVISION, BLOB = "d" * 40, "e" * 40
CHAT = {"tokenizer_config": {"chat_template": HIDDEN}}
HARDWARE = {
    "source": "host",
    "memory": {"total_bytes": 32 * GIB},
    "disks": [{"free_bytes": 100 * GIB}],
    "gpu_vram": None,
}


def file(name, size, digest):
    return {"rfilename": name, "size": size, "lfs": {"sha256": digest}}


def model(name, *files, **fields):
    return {
        "id": name,
        "gated": False,
        "pipeline_tag": "text-generation",
        "tags": ["license:apache-2.0"],
        "downloads": 5,
        "likes": 1,
        "lastModified": "2026-12-01T00:00:00.000Z",
        "gguf": {"total": 8_000_000_000, "chat_template": HIDDEN},
        "siblings": list(files),
        **fields,
    }


MODELS = {
    row["id"]: row
    for row in (
        model(
            "lab/good",
            file("good-Q4.gguf", 5 * GIB, SMALL),
            file("good-F16.gguf", 40 * GIB, LARGE),
            file("mmproj-good.gguf", GIB, PROJECTOR),
            file("good-Q8-00001-of-00002.gguf", 5 * GIB, LARGE),
        ),
        model("lab/huge", file("huge.gguf", 90 * GIB, LARGE), gguf={"total": 10**12}),
        model("lab/gated", file("gated.gguf", GIB, SMALL), gated="auto"),
        model(
            "lab/weights",
            file("model.safetensors", GIB, SMALL),
            {"rfilename": "config.json", "size": 9, "blobId": BLOB},
            {"rfilename": "modeling.py", "size": 9, "blobId": BLOB},
            gguf=None,
            sha=REVISION,
            config=CHAT,
            safetensors={"total": 10**9, "parameters": {"BF16": 5 * 10**8}},
        ),
        model(
            "lab/licensed",
            file("model.safetensors", GIB, SMALL),
            {"rfilename": "config.json", "size": 9, "blobId": BLOB},
            gated="auto",
            gguf=None,
            sha=REVISION,
            config=CHAT,
            safetensors={"total": 10**9, "parameters": {"BF16": 5 * 10**8}},
        ),
        model("lab/translate", file("t.gguf", GIB, SMALL), pipeline_tag="translation"),
        model("lab/voice", file("v.gguf", GIB, SMALL), pipeline_tag="text-to-speech"),
        model(
            "BILGEM-AI/Bilge-9B-base",
            file("model.safetensors", 5 * GIB, SMALL),
            {"rfilename": "config.json", "size": 9, "blobId": BLOB},
            sha=REVISION,
            gated="auto",
            gguf=None,
            safetensors={"total": 9_031_693_312},
            cardData={"license": "other", "license_name": "bilge-community-1.0"},
        ),
    )
}


class Upstream:
    """One loopback server for the hub paths and one for the engine."""

    def __init__(self):
        self.searches, self.pulls, self.errors = [], [], []
        self.mode = "ok"
        self.closed = asyncio.Event()
        # None: the optional server is not installed.
        self.server, self.access, self.commands = None, "granted", []
        self.loaded = ["qwen3:30b-a3b"]

    def control(self, method, target, body):
        """The optional vLLM server and the engine calls made before a start."""
        if target == "/api/ps":
            return 200, {"models": [{"name": name} for name in self.loaded]}
        if target == "/api/generate":
            assert body["keep_alive"] == 0
            self.loaded.remove(body["model"])
            self.commands.append(("unload", body["model"]))
            return 200, {}
        if self.server is None:
            return 404, {}
        if target == "/state":
            return 200, self.server
        self.commands.append((target, body))
        if target == "/access":
            return 200, {"status": self.access}
        if target == "/start":
            if self.mode == "full":
                return 409, {"error": "insufficient_memory"}
            self.server |= {"state": "starting", "repository": body["repository"]}
            return 202, {}
        assert target == "/stop"
        self.server |= {"state": "stopped", "repository": None}
        return 200, {}

    def hub(self, target):
        path, _, query = target.partition("?")
        fields = parse_qs(query)
        if path == "/hub/api/models":
            text = fields["search"][0]
            self.searches.append(text)
            rows = [m for m in MODELS.values() if text in m["id"]]
            if "filter" in fields:
                assert fields["filter"] == ["gguf"]
                rows = [m for m in rows if m["gguf"]]
            return 200, [{k: v for k, v in m.items() if k != "siblings"} for m in rows]
        assert fields == {"blobs": ["true"]}
        name = unquote(path.removeprefix("/hub/api/models/"))
        return (200, MODELS[name]) if name in MODELS else (401, {"error": HIDDEN})

    async def serve(self, reader, writer):
        try:
            head = (await reader.readuntil(b"\r\n\r\n")).decode()
            method, target, _ = head.split("\r\n")[0].split()
            assert "authorization" not in head.lower()
            if target.startswith("/hub/"):
                assert method == "GET"
                status, body = self.hub(target)
                data = encode(body)
                writer.write(
                    f"HTTP/1.1 {status} T\r\nContent-Length: {len(data)}\r\n"
                    "Connection: close\r\n\r\n".encode()
                    + data
                )
                await writer.drain()
                return
            length = head.lower().partition("content-length:")[2].split("\r\n")[0]
            body = json.loads(await reader.readexactly(int(length or 0)) or b"null")
            if target not in ("/api/pull", "/install"):
                status, reply = self.control(method, target, body)
                data = encode(reply)
                writer.write(
                    f"HTTP/1.1 {status} T\r\nContent-Length: {len(data)}\r\n"
                    "Connection: close\r\n\r\n".encode()
                    + data
                )
                await writer.drain()
                return
            assert method == "POST"
            self.pulls.append(body)
            writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n")

            def line(**event):
                writer.write(encode(event) + b"\n")

            if target == "/install":
                if self.mode == "denied":
                    line(error="license_approval_required")
                else:
                    if self.mode != "partial":
                        line(status="pulling", digest="sha256:" + SMALL, total=GIB)
                    line(status="pulling", digest="config.json", total=9, completed=9)
                    line(status="success")
                await writer.drain()
                return
            digest = LARGE if self.mode == "swapped" else SMALL
            line(status="pulling manifest")
            line(status="pulling", digest=f"sha256:{digest}", total=5 * GIB)
            line(
                status="pulling",
                digest=f"sha256:{digest}",
                total=5 * GIB,
                completed=2 * GIB,
            )
            await writer.drain()
            if self.mode == "hold":
                self.closed.clear()
                await reader.read(1)
                self.closed.set()
                return
            if self.mode == "error":
                line(error=HIDDEN)
            else:
                line(status="pulling", digest="sha256:" + PROJECTOR, total=GIB)
                line(status="success")
            await writer.drain()
        except (AssertionError, KeyError, ValueError, IndexError) as exc:
            self.errors.append(exc)
        except ConnectionError:
            self.closed.set()
        finally:
            writer.close()


async def model_server(call, install, settled, upstream):
    """Safetensors models need the optional server and never reach Ollama."""

    async def change(repository, status=202, code=None):
        body = {"repository": repository}
        return await call("PUT", "/server", status, code, json=body)

    async def reasons(name):
        row = (await call("GET", "/models/" + name))["model"]
        (variant,) = row["variants"]
        assert (variant["engine"], variant["file"]) == ("vllm", "safetensors")
        assert variant["installable"] is (not variant["reasons"])
        return variant["reasons"]

    assert (await call("GET", "/server"))["state"] == "unavailable"
    await change(None, 503, "MODEL_SERVER_UNAVAILABLE")

    upstream.server = {
        "state": "stopped",
        "repository": None,
        "error": None,
        "access_token": False,
        "memory_bytes": 32 * GIB,
        "free_memory_bytes": 30 * GIB,
        "models": [],
    }
    assert await reasons("lab/weights") == []
    assert await reasons("lab/licensed") == ["access_token_required"]
    upstream.server["access_token"] = True
    upstream.access = "denied"
    assert await reasons("lab/licensed") == ["license_approval_required"]
    await install("lab/licensed", "safetensors", 409, "MODEL_INCOMPATIBLE")
    upstream.access = "granted"
    assert await reasons("lab/licensed") == []
    rows = (await call("GET", "/models", params={"query": "lab"}))["models"]
    states = {m["id"]: m["compatibility"]["status"] for m in rows}
    # Approval is checked for one account when the model is opened.
    assert (states["lab/weights"], states["lab/licensed"]) == ("compatible", "unknown")

    upstream.pulls.clear()
    row = await install("lab/licensed", "safetensors")
    assert row["engine"] == "vllm"
    assert (await settled("installed"))["size_bytes"] == GIB + 9
    # Python code stays out, and the revision is pinned.
    assert upstream.pulls == [
        {
            "repository": "lab/licensed",
            "revision": REVISION,
            "files": [
                {
                    "name": "model.safetensors",
                    "size": GIB,
                    "sha256": SMALL,
                    "blob": None,
                },
                {"name": "config.json", "size": 9, "sha256": None, "blob": BLOB},
            ],
        }
    ]
    for mode, error in (
        ("denied", "license_approval_required"),
        ("partial", "unexpected_content"),
    ):
        upstream.mode = mode
        await install("lab/weights", "safetensors")
        await settled("failed", error)
    upstream.mode = "ok"

    await change("lab/licensed", 404, "MODEL_NOT_INSTALLED")
    upstream.server["models"] = [
        {"repository": name, "revision": REVISION, "size_bytes": size}
        for name, size in (("lab/licensed", GIB), ("lab/huge", 90 * GIB))
    ]
    listed = {m["repository"]: m for m in (await call("GET", "/server"))["models"]}
    assert listed["lab/licensed"]["fits"] and not listed["lab/huge"]["fits"]
    upstream.commands.clear()
    await change("lab/huge", 409, "MODEL_INCOMPATIBLE")
    await call("PUT", "/server", 422, "INVALID_REQUEST", json={})
    assert not upstream.commands

    upstream.mode = "full"
    await change("lab/licensed", 409, "INSUFFICIENT_MEMORY")
    upstream.mode, upstream.loaded = "ok", ["qwen3:30b-a3b"]
    upstream.commands.clear()
    started = await change("lab/licensed")
    assert (started["state"], started["repository"]) == ("starting", "lab/licensed")
    # Ollama gives its memory back before vLLM claims any.
    need = listed["lab/licensed"]["required_memory_bytes"]
    assert upstream.commands == [
        ("unload", "qwen3:30b-a3b"),
        ("/start", {"repository": "lab/licensed", "memory_bytes": need}),
    ]
    await change("lab/licensed", 409, "MODEL_SERVER_BUSY")
    # The GPU is released once the model answers, so the next start is admitted.
    upstream.server["state"] = "running"
    await asyncio.sleep(1.5)
    await change("lab/licensed")
    upstream.server["state"] = "failed"
    assert (await change(None))["state"] == "stopped"
    upstream.server = None


async def check(context, keys, upstream):
    _, url, db, _ = context
    upstream.__init__()
    admin = {"Authorization": f"Bearer {keys['admin']}"}
    async with ContractClient(base_url=url, trust_env=False, timeout=30) as client:

        async def call(method, path, status=200, code=None, **kwargs):
            response = await client.request(
                method, BASE + path, headers=admin, **kwargs
            )
            assert response.status_code == status, (path, response.text)
            assert HIDDEN not in response.text
            if status == 204:
                return None
            body = response.json()
            assert code is None or body["detail"]["error"]["code"] == code, body
            return body

        async def install(name, file, status=202, code=None, **extra):
            body = {"repository": name, "file": file, "accept_license": True, **extra}
            return await call("POST", "/installs", status, code, json=body)

        async def settled(state, error=None):
            async with asyncio.timeout(10):
                while True:
                    row = (await call("GET", "/installs"))["installs"][0]
                    if row["state"] != "downloading":
                        assert (row["state"], row["error"]) == (state, error), row
                        return row
                    await asyncio.sleep(0.05)

        # A denied caller reaches neither the hub nor the engine.
        for headers in ({}, {"Authorization": f"Bearer {keys['normal']}"}):
            for method, path in (
                ("GET", "/models?query=lab"),
                ("GET", "/models/lab/good"),
                ("PUT", "/favorites/lab/good"),
                ("DELETE", "/favorites/lab/good"),
                ("GET", "/installs"),
                ("POST", "/installs"),
                ("DELETE", "/installs/x"),
                ("GET", "/server"),
                ("PUT", "/server"),
            ):
                denied = await client.request(method, BASE + path, headers=headers)
                assert denied.status_code == 401, path
        assert not upstream.searches and not upstream.pulls

        found = await call("GET", "/models", params={"query": "lab"})
        assert upstream.searches == ["lab", "lab"]
        assert found["hardware"]["memory_bytes"] == 32 * GIB
        states = {
            m["id"]: (m["compatibility"]["status"], m["compatibility"]["reasons"])
            for m in found["models"]
        }
        assert states == {
            "lab/good": ("compatible", []),
            "lab/huge": ("incompatible", ["insufficient_memory", "insufficient_disk"]),
            "lab/gated": ("incompatible", ["license_approval_required"]),
            "lab/weights": ("incompatible", ["model_server_unavailable"]),
            "lab/licensed": (
                "incompatible",
                ["model_server_unavailable", "license_approval_required"],
            ),
            "lab/translate": ("compatible", []),
            "lab/voice": ("incompatible", ["unsupported_task"]),
        }, states

        detail = (await call("GET", "/models/lab/good"))["model"]
        variants = {v["file"]: v for v in detail["variants"]}
        assert variants["good-Q4.gguf"]["installable"]
        assert variants["good-Q4.gguf"]["size_bytes"] == 6 * GIB
        assert variants["good-F16.gguf"]["reasons"] == ["insufficient_memory"]
        split = variants["good-Q8-00001-of-00002.gguf"]
        assert split["reasons"] == ["unsupported_file"]
        await call("GET", "/models/lab/absent", 404, "HUB_MODEL_NOT_FOUND")
        for path in ("/models/lab/a%2Fb", "/models/lab/..%2F", "/favorites/a%3F/b"):
            method = "PUT" if "favorites" in path else "GET"
            await call(method, path, 422, "INVALID_REQUEST")
        await call("DELETE", "/favorites/a%3F/b", 422, "INVALID_REQUEST")
        await call("GET", "/models", 422, params={"query": "x" * 101})

        # The recommended list stays visible when a repository cannot be read.
        featured = {m["id"]: m for m in (await call("GET", "/models"))["models"]}
        bilge = featured["BILGEM-AI/Bilge-9B-base"]
        assert bilge["recommended"] and bilge["license"] == "bilge-community-1.0"
        assert bilge["compatibility"]["reasons"] == [
            "model_server_unavailable",
            "no_chat_template",
            "license_approval_required",
        ]
        absent = featured["Qwen/Qwen3-30B-A3B-GGUF"]["compatibility"]
        assert absent["status"] == "unknown" and absent["reasons"] == ["not_found"]
        assert "lab/good" not in featured
        await call("PUT", "/favorites/lab/absent", 404, "HUB_MODEL_NOT_FOUND")
        for _ in range(2):
            await call("PUT", "/favorites/lab/good", 204)
        featured = {m["id"]: m for m in (await call("GET", "/models"))["models"]}
        assert featured["lab/good"]["favorite"]
        await call("DELETE", "/favorites/lab/good", 204)

        # Direct API calls cannot bypass the console's disabled buttons.
        for name, target in (
            ("lab/good", "good-F16.gguf"),
            ("lab/good", "good-Q8-00001-of-00002.gguf"),
            ("lab/huge", "huge.gguf"),
            ("lab/gated", "gated.gguf"),
            ("lab/voice", "v.gguf"),
            ("lab/weights", "safetensors"),
        ):
            await install(name, target, 409, "MODEL_INCOMPATIBLE")
        for target in ("mmproj-good.gguf", "absent.gguf"):
            await install("lab/good", target, 404, "HUB_MODEL_NOT_FOUND")
        for bad in (
            {"accept_license": False},
            {"repository": "lab/../good"},
            {"extra": 1},
        ):
            await install("lab/good", "good-Q4.gguf", 422, "INVALID_REQUEST", **bad)
        assert not upstream.pulls and not await db.fetchval(
            "SELECT count(*) FROM model_installs"
        )

        started = await install("lab/good", "good-Q4.gguf")
        assert started["state"] == "downloading" and started["sha256"] == SMALL
        done = await settled("installed")
        assert done["completed_bytes"] == done["size_bytes"] == 6 * GIB
        assert upstream.pulls == [
            {"model": "hf.co/lab/good:good-Q4.gguf", "stream": True}
        ]

        # The engine may only fetch the reviewed digest.
        for mode, error in (
            ("swapped", "unexpected_content"),
            ("error", "engine_error"),
        ):
            upstream.mode = mode
            await install("lab/good", "good-Q4.gguf")
            await settled("failed", error)

        upstream.mode = "hold"
        running = await install("lab/good", "good-Q4.gguf")
        await install("lab/good", "good-Q4.gguf", 409, "MODEL_INSTALL_RUNNING")
        await call("DELETE", "/installs/not-an-id", 422, "INVALID_REQUEST")
        await call("DELETE", f"/installs/{running['id']}", 204)
        await asyncio.wait_for(upstream.closed.wait(), 10)
        await settled("cancelled")
        gone = f"/installs/{running['id']}"
        await call("DELETE", gone, 404, "MODEL_INSTALL_NOT_FOUND")

        # A gateway that stopped during a download does not block the next one.
        await db.execute(
            """INSERT INTO model_installs
               (id,repository,file,sha256,size_bytes,state,updated_at)
               VALUES (gen_random_uuid(),'lab/old','o','x',1,'downloading',
                       now()-interval '2 minutes')"""
        )
        upstream.mode = "ok"
        await install("lab/good", "good-Q4.gguf")
        await settled("installed")
        assert (
            await db.fetchval(
                "SELECT error FROM model_installs WHERE repository='lab/old'"
            )
            == "interrupted"
        )
        await model_server(call, install, settled, upstream)

    audit = await db.fetch(
        "SELECT action,details_json FROM audit_log ORDER BY created_at"
    )
    actions = [row["action"] for row in audit]
    assert actions.count("model.install") == 8
    assert actions.count("model.server_start") == 3
    assert actions.count("model.server_stop") == 1
    assert actions.count("model.install_cancel") == 1
    first = next(r for r in audit if r["action"] == "model.install")
    assert json.loads(first["details_json"])["license_accepted"] is True
    assert not upstream.errors, upstream.errors
    return states, sorted(actions)


async def main():
    upstream = Upstream()
    server = await asyncio.start_server(upstream.serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server:
        async with gateways(port, cloud_port=port, hardware=HARDWARE) as (
            roles,
            keys,
            _,
        ):
            upgraded, fresh = [await check(roles[r], keys, upstream) for r in ROLES]
            assert upgraded == fresh
        # A CPU profile has no local engine, so nothing is installable.
        async with gateways(
            port,
            cloud_port=port,
            hardware=HARDWARE,
            device_profile="vps-cpu",
            include_upgraded=False,
        ) as (roles, keys, _):
            upstream.__init__()
            async with ContractClient(
                base_url=roles["fresh"][1],
                trust_env=False,
                headers={"Authorization": f"Bearer {keys['admin']}"},
            ) as client:
                response = await client.post(
                    BASE + "/installs",
                    json={
                        "repository": "lab/good",
                        "file": "good-Q4.gguf",
                        "accept_license": True,
                    },
                )
                assert response.status_code == 409 and not upstream.pulls
    print("Local model hub: compatibility, favorites, downloads and denials OK")


if __name__ == "__main__":
    asyncio.run(main())
