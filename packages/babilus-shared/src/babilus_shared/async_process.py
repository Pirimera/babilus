"""Admission and cancellation for workers which run local CPU processes."""

from __future__ import annotations

import asyncio
import math
import os
import signal
from collections.abc import Sequence

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import responses as _responses
from . import stream_asgi as _asgi

_CHUNK = 64 * 1024


class InferenceGuard:
    """Bound /infer before JSON parsing. Health and readiness stay independent."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        service: str,
        timeout: float,
        max_body_bytes: int,
        concurrency: int | None = None,
    ) -> None:
        if concurrency is None:
            concurrency = int(os.environ.get("WORKER_PROCESS_CONCURRENCY", "2"))
        if (
            type(concurrency) is not int
            or concurrency <= 0
            or not math.isfinite(timeout)
            or timeout <= 0
            or type(max_body_bytes) is not int
            or max_body_bytes <= 0
        ):
            raise ValueError("Worker inference limits must be positive")
        self.app = app
        self.service = service
        self.timeout = timeout
        self.max_body_bytes = max_body_bytes
        self.slots = asyncio.Semaphore(concurrency)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or not scope["path"].endswith("/infer")
            or scope["method"] != "POST"
        ):
            await self.app(scope, receive, send)
            return

        async def reject(status: int) -> None:
            response = JSONResponse(
                _responses.failed(self.service, "Inference failed"), status_code=status
            )
            try:
                async with asyncio.timeout(1):
                    await response(scope, receive, send)
            except (OSError, TimeoutError):
                # Rejecting a stalled or disconnected client must not hold the slot.
                return

        for key, value in scope.get("headers", ()):
            if key.lower() == b"content-length":
                if not value.isdigit() or len(value) > 20:
                    await reject(400)
                    return
                if int(value) > self.max_body_bytes:
                    await reject(413)
                    return

        # Do not accumulate a backlog of request bodies in memory.
        if self.slots.locked():
            await reject(503)
            return

        async with self.slots:
            deadline = asyncio.get_running_loop().time() + self.timeout
            consumed = asyncio.Event()
            size = 0
            started = False

            async def read() -> Message:
                nonlocal size, started
                message = await receive()
                if message["type"] == "http.disconnect":
                    raise asyncio.CancelledError
                size += len(message.get("body", b""))
                if size > self.max_body_bytes:
                    started = True
                    await reject(413)
                    raise asyncio.CancelledError
                if not message.get("more_body", False):
                    consumed.set()
                return message

            async def after_body() -> Message:
                # Only the endpoint reads body chunks. Then the watcher takes over.
                await consumed.wait()
                return await receive()

            async def produce(write: Send) -> None:
                async def track(message: Message) -> None:
                    nonlocal started
                    started = True
                    await write(message)

                try:
                    async with asyncio.timeout_at(deadline):
                        await self.app(scope, read, track)
                except TimeoutError:
                    if not started:
                        await reject(504)

            await _asgi.run_until_disconnect(
                after_body, send, produce, deadline=deadline
            )


async def _write_input(stdin: asyncio.StreamWriter, data: bytes) -> None:
    try:
        view = memoryview(data)
        for start in range(0, len(data), _CHUNK):
            stdin.write(view[start : start + _CHUNK])
            await stdin.drain()
    except (BrokenPipeError, ConnectionResetError):
        # A decoder may finish after a single frame without consuming all input.
        pass
    finally:
        stdin.close()


async def _kill_and_reap(spawn: asyncio.Task[asyncio.subprocess.Process]) -> None:
    # The caller owns the launch error or cancellation. Only a successful
    # launch gives this cleanup task a process group to reap.
    (child,) = await asyncio.gather(spawn, return_exceptions=True)
    if isinstance(child, BaseException):
        return
    # The runner starts a fresh session. Descendants may own a pipe even after
    # the session leader exits. Close the entire group, then drain paused output.
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    if child.stdout:
        while await child.stdout.read(_CHUNK):
            pass
    await child.wait()


async def _communicate(
    child: asyncio.subprocess.Process,
    input_bytes: bytes,
    max_output_bytes: int,
) -> bytes:
    assert child.stdout is not None and child.stdin is not None
    writer = asyncio.create_task(_write_input(child.stdin, input_bytes))
    output = bytearray()
    try:
        while chunk := await child.stdout.read(_CHUNK):
            if len(output) + len(chunk) > max_output_bytes:
                raise ValueError("Process output exceeded limit")
            output.extend(chunk)
        await writer
        if await child.wait() != 0:
            raise ValueError("Media process failed")
        return bytes(output)
    finally:
        writer.cancel()
        await asyncio.gather(writer, return_exceptions=True)


async def run_process(
    args: Sequence[str], *, input_bytes: bytes, max_output_bytes: int, timeout: float
) -> bytes:
    """Run an executable without a shell. Bound stdout and discard private stderr."""
    if not math.isfinite(timeout) or timeout <= 0 or max_output_bytes <= 0:
        raise ValueError("Process limits must be positive")
    spawn = asyncio.create_task(
        asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,
            limit=_CHUNK,
        )
    )
    try:
        async with asyncio.timeout(timeout):
            # Cancellation during spawn must not lose the new PID.
            child = await asyncio.shield(spawn)
            return await _communicate(child, input_bytes, max_output_bytes)
    except BaseException:
        cleanup = asyncio.create_task(_kill_and_reap(spawn))
        try:
            await asyncio.shield(cleanup)
        except asyncio.CancelledError:
            await cleanup
            raise
        raise
