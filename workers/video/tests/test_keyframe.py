"""Video worker tests."""

import asyncio
import base64
import shutil
import subprocess

import pytest
from src.keyframe import _keyframe_settings, extract_keyframes


def test_keyframe_settings_defaults() -> None:
    assert _keyframe_settings({}, {}) == (5, 5)


def test_keyframe_settings_from_options() -> None:
    options = {"video": {"keyframe": {"interval_sec": 2, "max_frames": 3}}}
    assert _keyframe_settings(options, {}) == (2, 3)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg must be installed")
def test_extract_frames_from_seekable_mp4(tmp_path) -> None:
    # The MP4 index is after the samples. A non-seekable decoder cannot replay them.
    movie = tmp_path / "example.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-threads",
            "1",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x240:rate=10:duration=3",
            "-c:v",
            "mpeg4",
            "-threads",
            "1",
            str(movie),
        ],
        timeout=10,
        check=True,
    )
    frames = asyncio.run(extract_keyframes(movie.read_bytes(), 1, 2))
    assert [frame["timestamp_ms"] for frame in frames] == [0, 1000]
    for frame in frames:
        data = base64.b64decode(frame["data_base64"], validate=True)
        assert data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9")


def test_unbounded_keyframe_request_is_limited() -> None:
    settings = {"video": {"keyframe": {"max_frames": 500}}}
    assert _keyframe_settings(settings, {}) == (5, 20)
    settings["video"]["keyframe"]["interval_sec"] = 10**8
    with pytest.raises(ValueError):
        _keyframe_settings(settings, {})
