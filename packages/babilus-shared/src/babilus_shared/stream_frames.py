"""Incremental framing for UTF-8 inference responses. The caller owns the HTTP stream."""

from __future__ import annotations

import re
from collections.abc import AsyncGenerator, AsyncIterable
from contextlib import aclosing

_MAX_FRAME_BYTES = 1024 * 1024
_LINE_END = re.compile(rb"[\r\n]")


def _decode(line: bytearray) -> str:
    try:
        return line.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("Invalid UTF-8 in stream") from None


async def _lines(chunks: AsyncIterable[bytes]) -> AsyncGenerator[tuple[str, int], None]:
    # Find ASCII separators before decoding so split UTF-8 characters survive,
    # and a sender withholding newlines cannot grow the buffer indefinitely.
    line = bytearray()
    after_cr = False
    async for chunk in chunks:
        start = 0
        while start < len(chunk):
            if after_cr:
                after_cr = False
                if chunk[start] == 10:
                    start += 1
                    continue
            match = _LINE_END.search(chunk, start)
            end = match.start() if match else len(chunk)
            if len(line) + end - start > _MAX_FRAME_BYTES:
                raise ValueError("Stream line too large")
            line.extend(chunk[start:end])
            if not match:
                break
            after_cr = chunk[end] == 13
            yield _decode(line), len(line)
            line.clear()
            start = end + 1
    if line:
        yield _decode(line), len(line)


async def ndjson_lines(chunks: AsyncIterable[bytes]) -> AsyncGenerator[str, None]:
    """Yield nonblank JSON lines, accepting a final line without a newline."""
    async with aclosing(_lines(chunks)) as lines:
        async for line, _ in lines:
            if line.strip():
                yield line


async def sse_data(chunks: AsyncIterable[bytes]) -> AsyncGenerator[str, None]:
    """Yield only complete SSE data events. The caller interprets any end marker."""
    data: list[str] = []
    size = 0
    first = True
    async with aclosing(_lines(chunks)) as lines:
        async for line, length in lines:
            if first:
                line = line.removeprefix("\ufeff")
                first = False
            if not line:
                if data:
                    payload = "\n".join(data)
                    data.clear()
                    if payload:
                        yield payload
                size = 0
                continue
            size += length + 1
            if size > _MAX_FRAME_BYTES:
                raise ValueError("Stream event too large")
            field, _, value = line.partition(":")
            if field == "data":
                data.append(value.removeprefix(" "))
    if data:
        raise ValueError("Incomplete stream event")
