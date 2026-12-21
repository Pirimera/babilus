"""Cancel the producer that owns upstream sockets on either ASGI disconnect signal."""

import asyncio
from collections.abc import Callable, Coroutine
from typing import Any

from starlette.types import Message, Receive, Send


async def run_until_disconnect(
    receive: Receive,
    send: Send,
    produce: Callable[[Send], Coroutine[Any, Any, None]],
    *,
    deadline: float | None = None,
) -> None:
    async def disconnected() -> None:
        while (await receive())["type"] != "http.disconnect":
            pass

    async def write(message: Message) -> None:
        try:
            async with asyncio.timeout_at(deadline):
                await send(message)
        except (OSError, TimeoutError):
            # ASGI 2.4 may signal a closed socket through send() before receive().
            # A stalled downstream write must not be reported as a provider fault.
            raise asyncio.CancelledError from None

    async with asyncio.TaskGroup() as tasks:
        response = tasks.create_task(produce(write))
        watcher = tasks.create_task(disconnected())
        _, pending = await asyncio.wait(
            (response, watcher), return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
