"""Shared media download limits for VLM requests."""

from collections.abc import AsyncIterator

import httpx
import pytest
from babilus_shared.media import (
    MediaTooLargeError,
    download_source,
    read_bounded_response,
)

pytestmark = pytest.mark.anyio


def _response(
    body: bytes | AsyncIterator[bytes],
    *,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    return httpx.Response(
        200,
        content=body,
        headers=headers,
        request=httpx.Request("GET", "https://example.com/media.bin"),
    )


async def test_read_bounded_response_returns_under_limit_body() -> None:
    assert await read_bounded_response(_response(b"small"), max_bytes=5) == b"small"


async def test_read_bounded_response_rejects_declared_over_limit_body() -> None:
    response = _response(b"", headers={"Content-Length": "6"})

    with pytest.raises(MediaTooLargeError, match="declared size 6 exceeds 5 bytes"):
        await read_bounded_response(response, max_bytes=5)


async def test_read_bounded_response_rejects_streamed_over_limit_body() -> None:
    async def chunks() -> AsyncIterator[bytes]:
        yield b"too"
        yield b"-large"

    response = _response(chunks())
    assert "Content-Length" not in response.headers
    with pytest.raises(MediaTooLargeError, match="download exceeded 5 bytes"):
        await read_bounded_response(response, max_bytes=5)


@pytest.mark.parametrize(
    ("source", "location", "followed"),
    [
        ("https", "http://media.invalid/final", False),
        ("https", "https://media.invalid/final", True),
        ("https", "/final", True),
        ("http", "https://media.invalid/final", True),
        ("http", "http://media.invalid/final", True),
    ],
)
async def test_download_never_leaves_https(
    source: str, location: str, followed: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SSRF_ALLOWED_HOSTS", "media.invalid")
    calls: list[str] = []

    def serve(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/start":
            return httpx.Response(302, headers={"Location": location})
        return httpx.Response(200, content=b"media")

    async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: async_client(transport=httpx.MockTransport(serve), **kwargs),
    )
    url = f"{source}://media.invalid/start"
    if followed:
        assert await download_source(url) == b"media"
        assert calls == ["/start", "/final"]
    else:
        with pytest.raises(ValueError, match="Insecure media redirect"):
            await download_source(url)
        assert calls == ["/start"]
