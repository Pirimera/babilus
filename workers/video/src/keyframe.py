"""Video keyframe extraction via ffmpeg."""

from __future__ import annotations

import base64
from typing import Any

from babilus_shared import ffmpeg_frames

DEFAULT_INTERVAL_SEC = 5
DEFAULT_MAX_FRAMES = 5


def _keyframe_settings(
    options: dict[str, Any], processing: dict[str, Any]
) -> tuple[int, int]:
    interval = DEFAULT_INTERVAL_SEC
    max_frames = DEFAULT_MAX_FRAMES
    for source in (options, processing):
        video = source.get("video")
        if not isinstance(video, dict):
            continue
        keyframe = video.get("keyframe")
        if not isinstance(keyframe, dict):
            continue
        raw_interval = keyframe.get("interval_sec")
        raw_max = keyframe.get("max_frames")
        if type(raw_interval) is int and raw_interval > 0:
            interval = raw_interval
        if type(raw_max) is int and raw_max > 0:
            max_frames = min(raw_max, 20)
    if interval > 86_400:
        raise ValueError("Invalid keyframe interval")
    return interval, max_frames


async def extract_keyframes(
    source_bytes: bytes, interval_sec: int, max_frames: int
) -> list[dict[str, object]]:
    frames = await ffmpeg_frames.render(
        source_bytes,
        filters=f"fps=1/{interval_sec}:round=up",
        max_frames=max_frames,
        max_output_bytes=16 * 1024 * 1024,
        timeout=120.0,
    )
    return [
        {
            "timestamp_ms": index * interval_sec * 1000,
            "content_type": "image/jpeg",
            "data_base64": base64.b64encode(data).decode("ascii"),
        }
        for index, data in enumerate(frames)
    ]
