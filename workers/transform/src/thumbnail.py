"""Thumbnail generation via ffmpeg."""

from __future__ import annotations

import base64
from typing import Any

from babilus_shared import ffmpeg_frames
from babilus_shared.media import (
    MAX_IMAGE_PIXELS,
    decode_image_base64,
    download_source,
    primary_url,
    run_media_sync,
)

DEFAULT_WIDTH = 400
DEFAULT_HEIGHT = 300


def _thumbnail_size(
    options: dict[str, Any], processing: dict[str, Any]
) -> tuple[int, int]:
    for source in (options, processing):
        transform = source.get("transform")
        if not isinstance(transform, dict):
            continue
        thumb = transform.get("thumbnail")
        if not isinstance(thumb, dict):
            continue
        width = thumb.get("width")
        height = thumb.get("height")
        if type(width) is int and width > 0 and type(height) is int and height > 0:
            return width, height
    return DEFAULT_WIDTH, DEFAULT_HEIGHT


def _check_size(width: int, height: int) -> None:
    if not (
        1 <= width <= 4096
        and 1 <= height <= 4096
        and width * height <= MAX_IMAGE_PIXELS
    ):
        raise ValueError("Invalid thumbnail size")


async def render_thumbnail(source_bytes: bytes, width: int, height: int) -> bytes:
    _check_size(width, height)
    scale = f"scale={width}:{height}:force_original_aspect_ratio=decrease"
    pad = f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"
    frames = await ffmpeg_frames.render(
        source_bytes,
        filters=f"{scale},{pad}",
        max_frames=1,
        max_output_bytes=8 * 1024 * 1024,
        timeout=60.0,
    )
    return frames[0]


async def make_thumbnail(
    input_urls: list[object],
    options: dict[str, Any],
    processing: dict[str, Any],
    job_id: str,
    *,
    image_base64: object = None,
) -> dict[str, object]:
    width, height = _thumbnail_size(options, processing)
    _check_size(width, height)
    if image_base64 is not None:
        if not isinstance(image_base64, str):
            raise ValueError("Invalid image input")
        source = await run_media_sync(decode_image_base64, image_base64)
    else:
        url = primary_url(input_urls)
        if not url:
            raise ValueError("Missing source media")
        source = await download_source(url)
    thumb = await render_thumbnail(source, width, height)

    return {
        "role": "thumbnail",
        "content_type": "image/jpeg",
        "data_base64": base64.b64encode(thumb).decode("ascii"),
        "storage_hint": f"thumbnails/{job_id}.jpg",
        "width": width,
        "height": height,
    }
