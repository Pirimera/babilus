"""Decode bounded, in-memory media into JPEGs without exposing paths to FFmpeg."""

from __future__ import annotations

import re

from . import async_process as _process
from .media import MAX_DOWNLOAD_BYTES, MAX_IMAGE_BYTES, MAX_IMAGE_PIXELS

# No playlist, concat or sequence-file demuxers. cache:pipe provides seeking
# for MP4 tracks whose metadata follows their samples, without a file URL.
_FORMATS = (
    "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,mpeg,mpegts,flv,mjpeg,"
    "gif,gif_pipe,jpeg_pipe,png_pipe,bmp_pipe,tiff_pipe,apng,webp_pipe"
)
_BOUNDARY = b"--ffmpeg\r\n"
_PART = re.compile(
    rb"Content-type: image/jpeg\r\nContent-length: (\d{1,10})\r\n\r\n", re.IGNORECASE
)


def _frames(data: bytes, max_frames: int) -> list[bytes]:
    """Use FFmpeg's multipart lengths so binary JPEG markers cannot split a frame."""
    frames: list[bytes] = []
    offset = 0
    while data.startswith(_BOUNDARY, offset):
        offset += len(_BOUNDARY)
        if offset == len(data) and frames:
            return frames
        header = _PART.match(data, offset)
        if header is None or len(frames) >= max_frames:
            break
        size = int(header[1])
        start = header.end()
        end = start + size
        if (
            size < 4
            or size > MAX_IMAGE_BYTES
            or data[start : start + 2] != b"\xff\xd8"
            or data[end - 2 : end + 2] != b"\xff\xd9\r\n"
        ):
            break
        frames.append(data[start:end])
        offset = end + 2
    raise ValueError("Invalid or missing JPEG frame")


async def render(
    data: bytes, *, filters: str, max_frames: int, max_output_bytes: int, timeout: float
) -> list[bytes]:
    if not data or len(data) > MAX_DOWNLOAD_BYTES:
        raise ValueError("Invalid media size")
    # Feed only the approved bytes through stdin. No protocol capable of opening
    # external media is available to the demuxer. Bound codec and filter threads.
    command = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-threads",
        "1",
        "-filter_threads",
        "1",
        "-protocol_whitelist",
        "cache,pipe",
        "-format_whitelist",
        _FORMATS,
        "-read_ahead_limit",
        str(min(MAX_DOWNLOAD_BYTES, 2**31 - 1)),
        "-max_pixels",
        str(min(MAX_IMAGE_PIXELS, 2**31 - 1)),
        "-i",
        "cache:pipe:0",
        "-map",
        "0:v:0",
        "-map_metadata",
        "-1",
        "-an",
        "-sn",
        "-dn",
        "-vf",
        filters,
        "-frames:v",
        str(max_frames),
        "-threads",
        "1",
        "-c:v",
        "mjpeg",
        "-q:v",
        "3",
        "-f",
        "mpjpeg",
        "pipe:1",
    ]
    output = await _process.run_process(
        command, input_bytes=data, max_output_bytes=max_output_bytes, timeout=timeout
    )
    return _frames(output, max_frames)
