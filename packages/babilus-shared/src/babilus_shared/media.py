"""Bounded media downloads and image admission shared by gateway and workers."""

from __future__ import annotations

import asyncio
import base64
import binascii
import io
import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any, ParamSpec, TypeVar
from weakref import WeakValueDictionary

import httpx

from . import url_security as _security

DEFAULT_DOWNLOAD_TIMEOUT = 60.0
DEFAULT_MAX_DOWNLOAD_BYTES = 256 * 1024 * 1024


def _limit(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{name} must be an integer") from None
    if value <= 0:
        raise ValueError(f"{name} must be greater than zero")
    return value


MAX_DOWNLOAD_BYTES = _limit("MAX_DOWNLOAD_BYTES", DEFAULT_MAX_DOWNLOAD_BYTES)
MAX_IMAGE_BYTES = min(MAX_DOWNLOAD_BYTES, _limit("MAX_IMAGE_BYTES", 32 * 1024 * 1024))
MAX_IMAGE_PIXELS = _limit("MAX_IMAGE_PIXELS", 50_000_000)
MEDIA_DOWNLOAD_CONCURRENCY = _limit("MEDIA_DOWNLOAD_CONCURRENCY", 2)
MAX_MEDIA_REDIRECTS = _limit("MAX_MEDIA_REDIRECTS", 5)

_slots: WeakValueDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    WeakValueDictionary()
)


_P = ParamSpec("_P")
_R = TypeVar("_R")


async def run_media_sync(
    function: Callable[_P, _R], *args: _P.args, **kwargs: _P.kwargs
) -> _R:
    """Keep the admission slot while a cancelled off-loop decoder owns its buffers."""
    task = asyncio.create_task(asyncio.to_thread(function, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        # A cancelled await cannot stop native code. Ignore any later cancellation
        # until work finishes, consuming errors without replacing the caller's cancellation.
        cleanup = asyncio.gather(task, return_exceptions=True)
        while not cleanup.done():
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError:
                continue
        raise


class MediaDownloadError(RuntimeError):
    """The network or storage service could not supply the requested bytes."""


class MediaTooLargeError(ValueError):
    """A download exceeds the byte budget or an image exceeds the pixel budget."""


def primary_url(input_urls: list[object]) -> str | None:
    for item in input_urls:
        if isinstance(item, dict):
            url = item.get("url")
            if isinstance(url, str) and url.strip():
                return url.strip()
        elif isinstance(item, str) and item.strip():
            return item.strip()
    return None


def _check_webp_canvas(data: bytes) -> None:
    # libwebp may allocate the canvas during Image.open itself. Read the dimensions
    # from the initial WebP chunk first, before creating its animation decoder.
    chunk = data[12:16]
    if chunk == b"VP8X" and len(data) >= 30:
        width = 1 + int.from_bytes(data[24:27], "little")
        height = 1 + int.from_bytes(data[27:30], "little")
    elif chunk == b"VP8L" and len(data) >= 25:
        dimensions = int.from_bytes(data[21:25], "little")
        width, height = 1 + (dimensions & 0x3FFF), 1 + ((dimensions >> 14) & 0x3FFF)
    elif chunk == b"VP8 " and len(data) >= 30:
        width = int.from_bytes(data[26:28], "little") & 0x3FFF
        height = int.from_bytes(data[28:30], "little") & 0x3FFF
    else:
        raise ValueError("Invalid WebP image")
    if width * height > MAX_IMAGE_PIXELS:
        raise MediaTooLargeError("Image exceeds pixel limit")


def validate_image(data: bytes, *, allow_pdf: bool = False) -> str:
    """Read raster headers before handing input to any native decoder or provider."""
    if len(data) > MAX_IMAGE_BYTES:
        raise MediaTooLargeError("Image exceeds byte limit")
    if allow_pdf and data.startswith(b"%PDF-"):
        # The OCR renderer enforces the pixel budget per page.
        return "application/pdf"

    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        _check_webp_canvas(data)

    # Video-only workers use download_source without the raster dependency.
    from PIL import Image

    supported = ("JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF", "AVIF")
    try:
        Image.init()
        formats = [fmt for fmt in supported if fmt in Image.OPEN]
        with Image.open(io.BytesIO(data), formats=formats) as image:
            pixels = image.width * image.height
            if not pixels or not image.format:
                raise ValueError("Invalid image")
            if pixels > MAX_IMAGE_PIXELS:
                raise MediaTooLargeError("Image exceeds pixel limit")
            if image.format == "TIFF":
                # TIFF pages can have unrelated dimensions. Seek only the headers.
                while True:
                    try:
                        image.seek(image.tell() + 1)
                    except EOFError:
                        break
                    pixels += image.width * image.height
                    if pixels > MAX_IMAGE_PIXELS:
                        raise MediaTooLargeError("Image exceeds pixel limit")
            elif image.format == "MPO":
                # Cameras embed previews after the main photo in a JPEG file.
                # Workers decode only the main photo.
                image.verify()
                return "image/jpeg"
            elif pixels * getattr(image, "n_frames", 1) > MAX_IMAGE_PIXELS:
                raise MediaTooLargeError("Image exceeds pixel limit")
            image.verify()
            return Image.MIME[image.format]
    except MediaTooLargeError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise MediaTooLargeError("Image exceeds pixel limit") from None
    except Exception:  # noqa: BLE001 - image plugins may include input in their exceptions
        raise ValueError("Invalid or unsupported image") from None


def decode_image_base64(encoded: str, *, allow_pdf: bool = False) -> bytes:
    """Reject oversize internal payloads before allocating a decoded buffer."""
    if len(encoded) > 4 * ((MAX_IMAGE_BYTES + 2) // 3):
        raise MediaTooLargeError("Encoded image exceeds byte limit")
    try:
        data = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise ValueError("Invalid base64 image") from None
    validate_image(data, allow_pdf=allow_pdf)
    return data


async def download_source(
    url: str, *, timeout: float = DEFAULT_DOWNLOAD_TIMEOUT
) -> bytes:
    async with _download(url, timeout=timeout, budget=MAX_DOWNLOAD_BYTES) as data:
        return data


async def download_image(
    url: str, *, timeout: float = DEFAULT_DOWNLOAD_TIMEOUT, allow_pdf: bool = False
) -> tuple[bytes, str]:
    async with _download(url, timeout=timeout, budget=MAX_IMAGE_BYTES) as data:
        mime = await run_media_sync(validate_image, data, allow_pdf=allow_pdf)
        return data, mime


@asynccontextmanager
async def _download(url: str, *, timeout: float, budget: int) -> AsyncIterator[bytes]:
    # One total deadline covers admission, all redirects, the body and header checks.
    slots = _slots.setdefault(
        asyncio.get_running_loop(), asyncio.Semaphore(MEDIA_DOWNLOAD_CONCURRENCY)
    )
    async with asyncio.timeout(timeout), slots:
        try:
            async with httpx.AsyncClient(
                timeout=timeout,
                trust_env=False,
                follow_redirects=False,
                headers={"Accept-Encoding": "identity"},
                event_hooks={"request": [_security.ssrf_request_hook]},
                # Hosts sharing a pinned IP must not reuse each other's TLS sessions.
                limits=httpx.Limits(max_keepalive_connections=0),
            ) as client:
                data = await _fetch(client, url, budget)
        except httpx.TimeoutException:
            raise TimeoutError("Media download timed out") from None
        except (httpx.InvalidURL, httpx.UnsupportedProtocol, UnicodeError):
            raise ValueError("Invalid media address") from None
        except httpx.HTTPError:
            # HTTPX exceptions can include paths, signed queries and redirect targets.
            raise MediaDownloadError("Media download failed") from None
        yield data


async def _fetch(client: httpx.AsyncClient, url: str, budget: int) -> bytes:
    # Automatic redirects read each intermediate body in full. Close them unread,
    # resolving relative locations against the original URL, never the pinned IP.
    target = httpx.URL(url)
    for hop in range(MAX_MEDIA_REDIRECTS + 1):
        async with client.stream("GET", target) as response:
            if not response.has_redirect_location:
                return await read_bounded_response(response, max_bytes=budget)
            if hop == MAX_MEDIA_REDIRECTS:
                break
            following = target.join(response.headers["location"])
            if target.scheme == "https" and following.scheme == "http":
                raise ValueError("Insecure media redirect")
            target = following
            client.cookies.clear()
    raise ValueError("Too many media redirects")


async def read_bounded_response(
    response: httpx.Response, *, max_bytes: int | None = None
) -> bytes:
    byte_budget = MAX_DOWNLOAD_BYTES if max_bytes is None else max_bytes
    if byte_budget <= 0:
        raise ValueError("max_bytes must be greater than zero")
    if response.is_server_error or response.status_code in (408, 429):
        raise MediaDownloadError(f"Media download failed (HTTP {response.status_code})")
    if not response.is_success:
        raise ValueError(f"Media download failed (HTTP {response.status_code})")
    # Prevent a compressed chunk from expanding before we can charge it to the budget.
    if (
        response.headers.get("Content-Encoding", "identity").strip().lower()
        != "identity"
    ):
        raise ValueError("Unexpected media content encoding")
    declared = response.headers.get("Content-Length")
    if declared is not None:
        try:
            declared_size = int(declared)
        except ValueError:
            raise ValueError("Invalid media content length") from None
        if declared_size < 0:
            raise ValueError("Invalid media content length")
        if declared_size > byte_budget:
            raise MediaTooLargeError(
                f"declared size {declared_size} exceeds {byte_budget} bytes"
            )

    # Avoid one retained Python object per chunk when the sender trickles bytes.
    with io.BytesIO() as body:
        async for chunk in response.aiter_bytes():
            if body.tell() + len(chunk) > byte_budget:
                raise MediaTooLargeError(f"download exceeded {byte_budget} bytes")
            body.write(chunk)
        return body.getvalue()


def resolve_input_url(
    payload: dict[str, Any], *, field: str = "image_url"
) -> str | None:
    direct = payload.get(field)
    if isinstance(direct, str) and direct.strip():
        return direct.strip()
    input_urls = payload.get("input_urls", [])
    if isinstance(input_urls, list):
        return primary_url(input_urls)
    return None
