"""Internal NDJSON transport. A write waits for ASGI before the next model read."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable

from babilus_shared import responses
from babilus_shared.stream_asgi import run_until_disconnect
from fastapi.responses import Response
from starlette.types import Receive, Scope, Send

from src.generation import Completion, Emit

logger = logging.getLogger(__name__)


def _line(**fields: object) -> bytes:
    return (
        json.dumps(fields, ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode()


class InferenceStream(Response):
    media_type = "application/x-ndjson"

    def __init__(
        self,
        run: Callable[[Emit], Awaitable[Completion]],
        *,
        model: str | None,
        timeout_seconds: float,
    ) -> None:
        self.status_code = 200
        self.background = None
        self.init_headers({"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
        self.run = run
        self.model = model
        self.timeout_seconds = timeout_seconds

    async def _generate(self, send: Send) -> Completion:
        """Interrupt the engine request once, then wait for its cleanup.

        A deadline, a failed write and a disconnect often coincide. A second
        cancellation would stop httpcore while it closes the engine connection,
        and the engine would continue to generate for a caller that has left.
        """
        unwinding = False

        async def emit(content: str) -> None:
            nonlocal unwinding
            try:
                await send(
                    {
                        "type": "http.response.body",
                        "body": _line(content=content),
                        "more_body": True,
                    }
                )
            except BaseException:
                unwinding = True
                raise

        async def produce() -> Completion:
            return await self.run(emit)

        task = asyncio.create_task(produce())
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if not unwinding:
                task.cancel()
            while not task.done():
                try:
                    await asyncio.wait((task,))
                except asyncio.CancelledError:
                    continue
            raise

    async def _respond(self, send: Send, deadline: float) -> None:
        await send(
            {"type": "http.response.start", "status": 200, "headers": self.raw_headers}
        )

        try:
            with responses.inference_boundary():
                async with asyncio.timeout_at(deadline):
                    completion = await self._generate(send)
                tail = _line(
                    done=True,
                    model=self.model,
                    finish_reason=completion.finish_reason,
                    usage=completion.usage,
                )
        except responses.InferenceFailure as exc:
            logger.warning("Streaming inference failed reason=%s", str(exc))
            tail = _line(error="INFERENCE_FAILED")
        await send({"type": "http.response.body", "body": tail, "more_body": False})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        deadline = asyncio.get_running_loop().time() + self.timeout_seconds

        await run_until_disconnect(
            receive,
            send,
            lambda write: self._respond(write, deadline),
            deadline=deadline,
        )
