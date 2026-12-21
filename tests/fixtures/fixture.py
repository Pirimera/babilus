"""Synthetic HTTP worker shared by both gateways, with no external dependencies."""

from __future__ import annotations

import asyncio
import json
import socket
import time
from collections import defaultdict
from contextlib import asynccontextmanager

USAGE = {"input_tokens": 11, "output_tokens": 5, "total_tokens": 16}
TEXT = ("Merhaba ", "world ", "مرحبا")
HIDDEN = "pilot-hidden-marker"
DELTA = ("<thi", "nk>", HIDDEN, "</think>\n", *TEXT)


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


class Worker:
    def __init__(self):
        self.calls = defaultdict(list)
        self.released = asyncio.Event()
        self.started = asyncio.Event()
        self.errors = 0

    async def handle(self, reader, writer):
        writer.get_extra_info("socket").setsockopt(
            socket.IPPROTO_TCP, socket.TCP_NODELAY, 1
        )
        try:
            while headers := await reader.readuntil(b"\r\n\r\n"):
                t0 = time.perf_counter()
                first, *other = headers.lower().split(b"\r\n")
                length = int(
                    next(
                        h.split(b":")[1]
                        for h in other
                        if h.startswith(b"content-length:")
                    )
                )
                if not 0 < length < 2**20:
                    raise ValueError
                payload = json.loads(await reader.readexactly(length))
                if not await self.respond(reader, writer, first, payload, t0):
                    break
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        except (
            AssertionError,
            KeyError,
            ValueError,
            IndexError,
            TypeError,
            TimeoutError,
            RuntimeError,
        ):
            # No worker request or exception content in diagnostics.
            self.errors += 1
        finally:
            writer.close()

    async def respond(self, reader, writer, first, payload, start):
        prompt = payload["prompt"]
        case = prompt.split("\n")[1]
        model = payload["model"]
        stream = first == b"post /infer/stream http/1.1"
        assert stream or first == b"post /infer http/1.1"
        assert payload["task"] == "chat_completions" and payload["locale"] == "tr"
        assert payload["input"] == "" and prompt.endswith("/no_think\n\nASSISTANT:")
        assert 0 < payload["timeout_seconds"] <= 120
        timing = [start, None]
        self.calls[case].append((model, stream, payload["options"], timing))

        if case in ("deadline", "disconnect-before"):
            self.started.set()
            await asyncio.wait_for(reader.read(1), 3)
            self.released.set()
            return False

        if case == "fail" or model == "unavailable":
            data = encode({"error": HIDDEN})
            status = b"503 Unavailable"
        elif not stream:
            data = encode(
                {
                    "status": "completed",
                    "output": "".join(DELTA),
                    "usage": None if case == "estimate" else USAGE,
                }
            )
            status = b"200 OK"
        else:
            writer.write(
                b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n"
                b"Content-Type: application/x-ndjson\r\n\r\n"
            )

            def chunk(raw):
                writer.write(b"%x\r\n" % len(raw) + raw + b"\r\n")

            for item in DELTA:
                raw = encode({"content": item}) + b"\r\n"
                # Fragment a non-ASCII scalar across HTTP chunk boundaries.
                if item == TEXT[-1]:
                    pos = raw.index(item.encode()) + 1
                    chunk(raw[:pos])
                    raw = raw[pos:]
                chunk(raw)
            if case in ("disconnect", "mid-deadline"):
                await writer.drain()
                self.started.set()
                await asyncio.wait_for(reader.read(1), 3)
                self.released.set()
                return False
            terminal = {"done": True, "finish_reason": "stop", "model": model}
            if case != "estimate":
                terminal["usage"] = USAGE
            if case == "corrupt":
                terminal["error"] = HIDDEN
            if case == "model-change":
                terminal["model"] = "changed"
            chunk(encode(terminal) + b"\n")
            writer.write(b"0\r\n\r\n")
            timing[1] = time.perf_counter()
            await writer.drain()
            return True

        writer.write(
            b"HTTP/1.1 " + status + b"\r\nContent-Type: application/json\r\n"
            b"Content-Length: %d\r\n\r\n" % len(data) + data
        )
        timing[1] = time.perf_counter()
        await writer.drain()
        return True


@asynccontextmanager
async def fixed_worker():
    instance = Worker()
    server = await asyncio.start_server(instance.handle, "127.0.0.1", 0)
    async with server:
        yield instance, server.sockets[0].getsockname()[1]
        assert instance.errors == 0, "Unexpected worker protocol error"
