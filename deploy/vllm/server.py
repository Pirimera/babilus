"""Run one vLLM model at a time for the gateway.

This file is mounted into the official vLLM image. It downloads reviewed files,
starts and stops the engine, and exposes only chat completions and the ID of the
running model. The engine itself listens on loopback. Reachable from the internal
network only.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

ORIGIN = "https://huggingface.co"
COMMAND = ["vllm", "serve"]
PORT = 8000
ENGINE_PORT = 8001
ENGINE = f"http://127.0.0.1:{ENGINE_PORT}"
GIB = 1 << 30
KV_CACHE = 6 * GIB
# The operating system and the other services share unified memory.
SHARED_RESERVE = 8 * GIB
START_SECONDS = 1800
BODY_BYTES = 8 * 1024 * 1024
CHUNK = 4 * 1024 * 1024
MARKER = "babilus.json"

REPOSITORY = re.compile(
    r"[A-Za-z0-9_-][A-Za-z0-9._-]{0,95}/[A-Za-z0-9_-][A-Za-z0-9._-]{0,95}"
)
REVISION = re.compile(r"[0-9a-f]{40}")
SHA256 = re.compile(r"[0-9a-f]{64}")
# No Python source, pickle or nested path can reach the engine.
FILE = re.compile(
    r"[A-Za-z0-9_][A-Za-z0-9._-]{0,199}\.(safetensors|json|jinja|model|txt|md)"
    r"|LICENSE|NOTICE"
)
FIELDS = {
    "model",
    "messages",
    "max_tokens",
    "temperature",
    "stream",
    "stream_options",
    "response_format",
    "chat_template_kwargs",
}


class Refused(Exception):
    """A static reason that is safe to return to the gateway."""

    def __init__(self, reason: str, status: int = 409) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status


def memory() -> tuple[int, int, bool]:
    """Total and free bytes for the model, and whether the system shares them."""
    with suppress(OSError, ValueError, subprocess.SubprocessError):
        rows = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=memory.total,memory.free",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            check=True,
            text=True,
            timeout=10,
        ).stdout.splitlines()
        total, free = (int(part) << 20 for part in rows[0].split(","))
        return total, free, False
    # Unified devices report no separate GPU memory.
    fields = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        name, _, rest = line.partition(":")
        fields[name] = int(rest.split()[0]) << 10
    return fields["MemTotal"], fields["MemAvailable"], True


def directory(root: Path, repository: str) -> Path:
    if not REPOSITORY.fullmatch(repository) or ".." in repository:
        raise Refused("invalid_request", 422)
    return root / repository.replace("/", "--")


class Store:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.partial = root / ".partial"
        self.token = os.environ.get("HF_TOKEN", "").strip()
        self.lock = asyncio.Lock()

    def installed(self) -> list[dict[str, Any]]:
        rows = []
        for marker in sorted(self.root.glob(f"*/{MARKER}")):
            with suppress(OSError, ValueError, KeyError):
                data = json.loads(marker.read_text())
                rows.append(
                    {k: data[k] for k in ("repository", "revision", "size_bytes")}
                )
        return rows

    def files(self, body: dict[str, Any]) -> list[dict[str, Any]]:
        files = body.get("files")
        if (
            not isinstance(files, list)
            or not 0 < len(files) <= 500
            or not REVISION.fullmatch(str(body.get("revision")))
        ):
            raise Refused("invalid_request", 422)
        for item in files:
            digest, blob = item.get("sha256"), item.get("blob")
            if (
                not FILE.fullmatch(str(item.get("name")))
                or type(item.get("size")) is not int
                or item["size"] < 0
                or not (
                    SHA256.fullmatch(str(digest))
                    if digest is not None
                    else REVISION.fullmatch(str(blob))
                )
            ):
                raise Refused("invalid_request", 422)
        if len({item["name"] for item in files}) != len(files):
            raise Refused("invalid_request", 422)
        return files

    async def open(
        self, client: httpx.AsyncClient, method: str, url: str, offset: int = 0
    ) -> httpx.Response:
        """Follow redirects inside the hub. Only the hub itself receives the token."""
        home = urlsplit(ORIGIN)
        for _ in range(5):
            target = urlsplit(url)
            same = (target.scheme, target.netloc) == (home.scheme, home.netloc)
            host = target.hostname or ""
            if not same and not (
                target.scheme == "https"
                and target.port in (None, 443)
                and target.username is None
                and host.endswith((".hf.co", ".huggingface.co"))
            ):
                raise Refused("unexpected_content")
            headers = {"Accept-Encoding": "identity"}
            if same and self.token:
                headers["Authorization"] = f"Bearer {self.token}"
            if offset:
                headers["Range"] = f"bytes={offset}-"
            request = client.build_request(method, url, headers=headers)
            response = await client.send(request, stream=True)
            if response.status_code not in (301, 302, 303, 307, 308):
                return response
            await response.aclose()
            url = urljoin(url, response.headers.get("location", ""))
        raise Refused("unexpected_content")

    async def access(self, repository: str, revision: str) -> str:
        directory(self.root, repository)
        if not REVISION.fullmatch(revision):
            raise Refused("invalid_request", 422)
        if not self.token:
            return "no_token"
        url = f"{ORIGIN}/{repository}/resolve/{revision}/config.json"
        try:
            async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
                response = await self.open(client, "HEAD", url)
                await response.aclose()
        except httpx.HTTPError:
            return "unavailable"
        if response.status_code == 200:
            return "granted"
        return "denied" if response.status_code in (401, 403) else "unavailable"

    async def fetch(
        self, client: httpx.AsyncClient, url: str, path: Path, item: dict[str, Any]
    ) -> AsyncIterator[int]:
        """Resume a partial file and verify the reviewed digest."""
        size, expected = item["size"], item.get("sha256")
        digest = hashlib.sha256()
        if expected is None:
            digest = hashlib.sha1(usedforsecurity=False)
            digest.update(b"blob %d\0" % size)
        done = path.stat().st_size if path.exists() else 0
        if done > size:
            path.unlink()
            done = 0

        def reread() -> None:
            with path.open("rb") as source:
                while data := source.read(CHUNK):
                    digest.update(data)

        if done:
            yield 0
            await asyncio.to_thread(reread)
        yield done
        if done < size or size == 0:
            response = await self.open(client, "GET", url, done)
            try:
                if response.status_code in (401, 403):
                    raise Refused("license_approval_required")
                if response.status_code != (206 if done else 200):
                    raise Refused("engine_error")
                with path.open("ab") as target:

                    def write(data: bytes) -> None:
                        digest.update(data)
                        target.write(data)

                    async for data in response.aiter_raw(CHUNK):
                        done += len(data)
                        if done > size:
                            raise Refused("unexpected_content")
                        await asyncio.to_thread(write, data)
                        yield done
            finally:
                await response.aclose()
        if done != size:
            raise Refused("engine_error")
        if digest.hexdigest() != (expected or item["blob"]):
            path.unlink()
            raise Refused("unexpected_content")

    async def install(self, body: dict[str, Any]) -> AsyncIterator[bytes]:
        repository, revision = str(body.get("repository")), body["revision"]
        final = directory(self.root, repository)
        work = self.partial / f"{final.name}@{revision}"

        def line(**event: Any) -> bytes:
            return json.dumps(event).encode() + b"\n"

        try:
            # Data of an older revision cannot complete this one.
            for old in self.partial.glob(f"{final.name}@*"):
                if old != work:
                    await asyncio.to_thread(shutil.rmtree, old)
            work.mkdir(parents=True, exist_ok=True)
            total = sum(item["size"] for item in body["files"])
            present = sum(p.stat().st_size for p in work.iterdir())
            if shutil.disk_usage(self.root).free < total - present + GIB:
                raise Refused("insufficient_disk")
            timeout = httpx.Timeout(60, connect=15)
            async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
                for item in body["files"]:
                    name, size = item["name"], item["size"]
                    label = f"sha256:{item['sha256']}" if item.get("sha256") else name
                    url = f"{ORIGIN}/{repository}/resolve/{revision}/{name}"
                    async for done in self.fetch(client, url, work / name, item):
                        yield line(
                            status="pulling", digest=label, total=size, completed=done
                        )
            marker = {
                "repository": repository,
                "revision": revision,
                "size_bytes": total,
            }
            (work / MARKER).write_text(json.dumps(marker))
            if final.exists():
                await asyncio.to_thread(shutil.rmtree, final)
            work.rename(final)
            yield line(status="success")
        except Refused as exc:
            yield line(error=exc.reason)
        except httpx.HTTPError:
            yield line(error="hub_unavailable")
        except OSError:
            yield line(error="engine_error")


class Engine:
    def __init__(self, store: Store) -> None:
        self.store = store
        self.state = "stopped"
        self.repository: str | None = None
        self.error: str | None = None
        self.process: asyncio.subprocess.Process | None = None
        self.task: asyncio.Task[None] | None = None
        self.lock = asyncio.Lock()
        self.client = httpx.AsyncClient(
            base_url=ENGINE,
            trust_env=False,
            timeout=httpx.Timeout(600, connect=5),
            limits=httpx.Limits(max_connections=64),
        )

    def view(self) -> dict[str, Any]:
        total, free, shared = memory()
        return {
            "state": self.state,
            "repository": self.repository,
            "error": self.error,
            "access_token": bool(self.store.token),
            "models": self.store.installed(),
            "memory_bytes": total,
            "free_memory_bytes": max(0, free - SHARED_RESERVE) if shared else free,
        }

    async def start(self, repository: str, required: int) -> None:
        path = directory(self.store.root, repository)
        async with self.lock:
            if self.state == "starting":
                raise Refused("busy")
            if not (path / MARKER).is_file():
                raise Refused("not_installed", 404)
            await self._stop()
            if self.view()["free_memory_bytes"] < required:
                raise Refused("insufficient_memory")
            self.state, self.repository, self.error = "starting", repository, None
            self.task = asyncio.create_task(self._run(path, repository))

    async def stop(self) -> None:
        async with self.lock:
            await self._stop()

    async def _stop(self) -> None:
        if self.task:
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task
        self.task = None
        self.state, self.repository, self.error = "stopped", None, None

    async def _kill(self) -> None:
        """The engine starts helper processes. Stop the whole group."""
        process, self.process = self.process, None
        if process is None:
            return
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGTERM)
        with suppress(TimeoutError):
            await asyncio.wait_for(process.wait(), 15)
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        await process.wait()

    async def _run(self, path: Path, repository: str) -> None:
        env = {k: v for k, v in os.environ.items() if k != "HF_TOKEN"}
        env |= {
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "VLLM_NO_USAGE_STATS": "1",
            "DO_NOT_TRACK": "1",
        }
        # Development endpoints accept arbitrary calls into the engine.
        env.pop("VLLM_SERVER_DEV_MODE", None)
        try:
            self.process = await asyncio.create_subprocess_exec(
                *COMMAND,
                str(path),
                *("--served-model-name", repository),
                *("--host", "127.0.0.1", "--port", str(ENGINE_PORT)),
                *("--load-format", "safetensors"),
                *("--kv-cache-memory-bytes", str(KV_CACHE)),
                *("--max-model-len", "auto", "--max-num-seqs", "8"),
                "--language-model-only",
                "--enforce-eager",
                "--no-trust-remote-code",
                "--disable-uvicorn-access-log",
                "--disable-fastapi-docs",
                env=env,
                start_new_session=True,
            )
            try:
                async with asyncio.timeout(START_SECONDS):
                    await self._ready()
                    await self._trial(repository)
            except TimeoutError:
                self.error = "start_timeout"
                return
            except (Refused, httpx.HTTPError, ValueError) as exc:
                self.error = exc.reason if isinstance(exc, Refused) else "trial_failed"
                return
            self.state = "running"
            await self.process.wait()
            self.error = "engine_stopped"
        except OSError:
            self.error = "start_failed"
        finally:
            await self._kill()
            self.state = "failed"

    async def _ready(self) -> None:
        assert self.process
        while True:
            if self.process.returncode is not None:
                raise Refused("start_failed")
            with suppress(httpx.HTTPError):
                response = await self.client.get("/health", timeout=5)
                if response.status_code == 200:
                    return
            await asyncio.sleep(1)

    async def _trial(self, repository: str) -> None:
        """A model that cannot answer a chat request never becomes available."""
        response = await self.client.post(
            "/v1/chat/completions",
            json={
                "model": repository,
                "messages": [
                    {"role": "system", "content": "You are a helpful assistant."},
                    {"role": "user", "content": "Reply with OK only."},
                ],
                "max_tokens": 16,
                "chat_template_kwargs": {"enable_thinking": False},
            },
        )
        if response.status_code != 200:
            raise Refused("trial_failed")
        content = response.json()["choices"][0]["message"]["content"]
        if not isinstance(content, str) or not content.strip():
            raise Refused("trial_failed")

    async def chat(self, payload: dict[str, Any]) -> Response:
        if self.state != "running":
            raise Refused("not_running", 503)
        messages = payload.get("messages")
        # Text only. The engine would otherwise fetch remote media itself.
        if (
            not payload.keys() <= FIELDS
            or not isinstance(messages, list)
            or not all(
                isinstance(m, dict)
                and m.keys() == {"role", "content"}
                and isinstance(m["content"], str)
                for m in messages
            )
        ):
            raise Refused("invalid_request", 422)
        if payload.get("model") != self.repository:
            raise Refused("model_not_loaded", 404)
        request = self.client.build_request(
            "POST", "/v1/chat/completions", json=payload
        )
        try:
            response = await self.client.send(request, stream=True)
        except httpx.HTTPError:
            raise Refused("engine_error", 502) from None
        if response.status_code != 200:
            # Engine errors can repeat the prompt.
            await response.aclose()
            raise Refused("engine_error", 502)

        async def body() -> AsyncIterator[bytes]:
            try:
                async for data in response.aiter_raw():
                    yield data
            finally:
                await response.aclose()

        kind = response.headers.get("content-type", "application/json")
        return StreamingResponse(body(), media_type=kind)


async def document(request: Request) -> dict[str, Any]:
    data = b""
    async for chunk in request.stream():
        data += chunk
        if len(data) > BODY_BYTES:
            raise Refused("invalid_request", 413)
    try:
        body = json.loads(data)
    except ValueError:
        raise Refused("invalid_request", 422) from None
    if not isinstance(body, dict):
        raise Refused("invalid_request", 422)
    return body


def application(root: Path) -> Starlette:
    store = Store(root)
    engine = Engine(store)

    async def state(_: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(engine.view))

    async def access(request: Request) -> Response:
        body = await document(request)
        status = await store.access(
            str(body.get("repository")), str(body.get("revision"))
        )
        return JSONResponse({"status": status})

    async def install(request: Request) -> Response:
        body = await document(request)
        body["files"] = store.files(body)
        repository = str(body.get("repository"))
        directory(root, repository)
        if store.lock.locked() or repository == engine.repository:
            raise Refused("busy")

        async def events() -> AsyncIterator[bytes]:
            async with store.lock:
                async for event in store.install(body):
                    yield event

        return StreamingResponse(events(), media_type="application/x-ndjson")

    async def start(request: Request) -> Response:
        body = await document(request)
        required = body.get("memory_bytes")
        if type(required) is not int or required <= 0:
            raise Refused("invalid_request", 422)
        await engine.start(str(body.get("repository")), required)
        return JSONResponse({"state": engine.state}, 202)

    async def stop(_: Request) -> Response:
        await engine.stop()
        return JSONResponse({"state": engine.state})

    async def models(_: Request) -> Response:
        # Answered here, not by the engine. A model that is still loading is absent.
        running = [engine.repository] if engine.state == "running" else []
        rows = [{"id": name, "object": "model"} for name in running]
        return JSONResponse({"object": "list", "data": rows})

    async def chat(request: Request) -> Response:
        return await engine.chat(await document(request))

    async def refused(_: Request, exc: Exception) -> Response:
        assert isinstance(exc, Refused)
        return JSONResponse({"error": exc.reason}, exc.status)

    @asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        store.partial.mkdir(parents=True, exist_ok=True)
        yield
        await engine.stop()
        await engine.client.aclose()

    return Starlette(
        routes=[
            Route("/state", state),
            Route("/access", access, methods=["POST"]),
            Route("/install", install, methods=["POST"]),
            Route("/start", start, methods=["POST"]),
            Route("/stop", stop, methods=["POST"]),
            Route("/v1/models", models),
            Route("/v1/chat/completions", chat, methods=["POST"]),
        ],
        exception_handlers={Refused: refused},
        lifespan=lifespan,
    )


def main() -> None:
    root = Path(os.environ.get("VLLM_MODELS_DIR", "/home/vllm/models"))
    uvicorn.run(
        application(root),
        host="0.0.0.0",
        port=PORT,
        access_log=False,
        log_level="warning",
        timeout_graceful_shutdown=20,
    )


if __name__ == "__main__":
    main()
