"""Synthetic Ollama and vLLM servers with scripted replies and recorded requests."""

from __future__ import annotations

import asyncio
import json
from collections import deque
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from tests.fixtures.fixture import HIDDEN, USAGE, encode

GENERATE = {"ollama": "/api/generate", "vllm": "/v1/chat/completions"}
MODELS = "/v1/models"


@dataclass(frozen=True)
class Reply:
    """Bytes on the wire. Each streamed item is one HTTP chunk."""

    chunks: tuple[bytes, ...] = ()
    status: int = 200
    stream: bool = False
    # close: normal end, cut: lost connection, hang: wait until the caller leaves.
    end: str = "close"


Script = Reply | Callable[[str, dict], Reply]


def split_scalar(frame):
    """Divide the first non-ASCII character between two HTTP chunks."""
    for index, byte in enumerate(frame):
        if byte >= 0x80:
            return [frame[: index + 1], frame[index + 1 :]]
    return [frame]


def ollama_frames(parts, model, reason, usage):
    frames = [encode({"model": model, "response": p, "done": False}) for p in parts]
    last = {"model": model, "response": "", "done": True, "done_reason": reason}
    if usage:
        last["prompt_eval_count"] = usage["input_tokens"]
        last["eval_count"] = usage["output_tokens"]
    return [f + b"\n" for f in frames], encode(last) + b"\n"


def vllm_frames(parts, model, reason, usage):
    def event(delta=None, finish=None, **extra):
        choices = [{"index": 0, "delta": delta, "finish_reason": finish}]
        body = {"model": model, "choices": [] if delta is None else choices, **extra}
        return b"data: " + encode(body) + b"\n\n"

    frames = [b": keepalive\n\n" + event({"role": "assistant", "content": ""})]
    frames += [event({"content": part}) for part in parts]
    # The finish frame is not the end of the stream. Usage and [DONE] follow it.
    frames.append(event({}, reason))
    tail = b""
    if usage:
        tail = event(usage=openai_usage(usage))
    return frames, tail + b"data: [DONE]\n\n"


def openai_usage(usage):
    return {
        "prompt_tokens": usage["input_tokens"],
        "completion_tokens": usage["output_tokens"],
        "total_tokens": usage["total_tokens"],
    }


def answer(*parts, reason="stop", usage=USAGE, model=None, end="close"):
    """The same answer in the protocol of whichever engine receives the request.

    ``end`` also accepts ``missing``, a complete HTTP body without an end marker,
    and ``error``, an engine error frame after the parts.
    """

    def build(engine, body):
        name = model or body["model"]
        if body["stream"]:
            make = ollama_frames if engine == "ollama" else vllm_frames
            frames, tail = make(parts, name, reason, usage)
            if engine == "vllm" and end in ("cut", "hang", "error"):
                frames.pop()  # Interrupted before the engine reported a finish.
            if end == "error":
                error = encode({"error": HIDDEN})
                tail = error + b"\n" if engine == "ollama" else b"data: %s\n\n" % error
            if end in ("close", "error"):
                frames.append(tail)
            chunks = tuple(c for frame in frames for c in split_scalar(frame))
            return Reply(chunks, stream=True, end=end if end == "hang" else CLOSE[end])
        if end == "error":
            return Reply((encode({"error": HIDDEN}),))
        if end == "hang":
            return Reply(end=end)
        text = "".join(parts)
        if engine == "ollama":
            data = {"model": name, "response": text, "done": True}
            data["done_reason"] = reason
            if usage:
                data["prompt_eval_count"] = usage["input_tokens"]
                data["eval_count"] = usage["output_tokens"]
        else:
            message = {"role": "assistant", "content": text}
            choice = {"index": 0, "message": message, "finish_reason": reason}
            data = {"model": name, "choices": [choice]}
            if usage:
                data["usage"] = openai_usage(usage)
        return Reply((encode(data),), end=CLOSE[end])

    return build


CLOSE = {"close": "close", "missing": "close", "error": "close", "cut": "cut"}


def raw(ollama, vllm):
    """Wire content that only one protocol can express, for either reply type."""

    def build(engine, body):
        data = ollama if engine == "ollama" else vllm
        if body["stream"]:
            data = data + b"\n" if engine == "ollama" else b"data: " + data + b"\n\n"
        return Reply((data,), stream=body["stream"])

    return build


def failure(status=503):
    return Reply((encode({"error": HIDDEN}),), status=status)


def listing(*models):
    return Reply((encode({"object": "list", "data": [{"id": m} for m in models]}),))


@dataclass
class Scenario:
    """Replies for one public request, and what the engines saw of it."""

    replies: dict[str, deque] = field(default_factory=dict)
    models: Reply | None = None
    requests: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    waiting: asyncio.Event = field(default_factory=asyncio.Event)
    closed: asyncio.Event = field(default_factory=asyncio.Event)
    abort: asyncio.Event = field(default_factory=asyncio.Event)


class Engines:
    def __init__(self):
        self.scenario = Scenario()
        self.port = None

    def prepare(self, *, ollama=(), vllm=(), models=None):
        replies = {"ollama": deque(ollama), "vllm": deque(vllm)}
        self.scenario = Scenario(replies, models)
        return self.scenario

    async def handle(self, reader, writer):
        try:
            while head := await reader.readuntil(b"\r\n\r\n"):
                # A later request must not change the record of an earlier one.
                scenario = self.scenario
                first, *lines = head.decode("ascii").rstrip().split("\r\n")
                headers = {
                    name.lower(): value.strip()
                    for name, _, value in (line.partition(":") for line in lines)
                }
                body = await reader.readexactly(int(headers.get("content-length", 0)))
                reply = self.select(scenario, first, headers, body)
                if not await self.send(scenario, reply, reader, writer):
                    break
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    def select(self, scenario, first, headers, body):
        method, path, _ = first.split(" ")
        engine = "vllm" if path.startswith("/v1/") else "ollama"
        # Engine calls share a client across tenants, so none may carry credentials.
        for name in ("cookie", "authorization", "proxy-authorization"):
            if name in headers:
                scenario.errors.append(f"{engine}: unexpected {name}")
        if engine == "vllm" and (method, path) == ("GET", MODELS):
            scenario.requests.append([engine, path])
            if scenario.models is not None:
                return scenario.models
        elif (method, path) == ("POST", GENERATE[engine]):
            payload = json.loads(body)
            scenario.requests.append([engine, path, payload])
            if scenario.replies.get(engine):
                reply = scenario.replies[engine].popleft()
                return reply(engine, payload) if callable(reply) else reply
        scenario.errors.append(f"{engine}: unexpected {method} {path}")
        return failure(500)

    async def send(self, scenario, reply, reader, writer):
        silent = reply.end == "hang" and not reply.chunks
        if not silent:
            size = sum(map(len, reply.chunks))
            framing = (
                "Transfer-Encoding: chunked"
                if reply.stream
                # A lost connection leaves the announced length unfulfilled.
                else f"Content-Length: {size + (reply.end == 'cut')}"
            )
            writer.write(
                f"HTTP/1.1 {reply.status} Synthetic\r\n{framing}\r\n"
                "Set-Cookie: engine=synthetic; Path=/\r\n\r\n".encode()
            )
            for chunk in reply.chunks:
                writer.write(
                    b"%x\r\n%s\r\n" % (len(chunk), chunk) if reply.stream else chunk
                )
                await writer.drain()
        if reply.end == "hang":
            scenario.waiting.set()
            await self.wait_closed(scenario, reader)
            return False
        if reply.end == "cut":
            return False
        if reply.stream:
            writer.write(b"0\r\n\r\n")
        await writer.drain()
        return True

    @staticmethod
    async def wait_closed(scenario, reader):
        async def peer():
            try:
                await reader.read(1)
            except ConnectionError:
                pass
            scenario.closed.set()

        tasks = [
            asyncio.create_task(peer()),
            asyncio.create_task(scenario.abort.wait()),
        ]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


@asynccontextmanager
async def synthetic_engines():
    engines = Engines()
    # Both protocols share a port because their paths never overlap. The isolated
    # gateway also uses one port for every service.
    server = await asyncio.start_server(engines.handle, "127.0.0.1", 0)
    async with server:
        engines.port = server.sockets[0].getsockname()[1]
        try:
            yield engines
        finally:
            engines.scenario.abort.set()
