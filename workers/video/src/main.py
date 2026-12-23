"""video-service — keyframe extraction for video analysis (ffmpeg)."""

from __future__ import annotations

from babilus_shared import responses
from babilus_shared.app_factory import create_worker_app
from babilus_shared.async_process import InferenceGuard
from babilus_shared.media import download_source, resolve_input_url

from src.keyframe import _keyframe_settings, extract_keyframes

SERVICE = "video-service"
_MOCK_JPEG = (
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0a"
    "HBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIy"
    "MjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAAIAAgDASIA"
    "AhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAj/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFAEB"
    "AAAAAAAAAAAAAAAAAAAAAP/EABQRAQAAAAAAAAAAAAAAAAAAAAD/2gAMAwEAAhEDEQA/AJ/AB//Z"
)
app, MOCK = create_worker_app(service=SERVICE, mock_env="VIDEO_MOCK")
app.add_middleware(
    InferenceGuard, service=SERVICE, timeout=120.0, max_body_bytes=256 * 1024
)


@app.post("/infer")
@responses.inference_errors(SERVICE)
async def infer(payload: dict[str, object]) -> dict[str, object]:
    task = str(payload.get("task", "keyframe"))
    if MOCK:
        return responses.mock_completed(
            SERVICE,
            task=task,
            keyframes=[
                {
                    "timestamp_ms": 0,
                    "content_type": "image/jpeg",
                    "data_base64": _MOCK_JPEG,
                }
            ],
        )

    url = resolve_input_url(payload)
    if not url:
        return responses.failed(SERVICE, "input url required")

    options = payload.get("options", {})
    processing = payload.get("processing", {})
    if not isinstance(options, dict):
        options = {}
    if not isinstance(processing, dict):
        processing = {}

    interval, max_frames = _keyframe_settings(options, processing)
    source = await download_source(url, timeout=120.0)
    keyframes = await extract_keyframes(source, interval, max_frames)

    return responses.completed(SERVICE, task=task, keyframes=keyframes)
