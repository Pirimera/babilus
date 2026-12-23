"""transform-service — CPU media transforms (thumbnail via ffmpeg)."""

from __future__ import annotations

from babilus_shared import responses
from babilus_shared.app_factory import create_worker_app
from babilus_shared.async_process import InferenceGuard
from babilus_shared.media import MAX_IMAGE_BYTES

from src.thumbnail import make_thumbnail

SERVICE = "transform-service"
app, MOCK = create_worker_app(service=SERVICE, mock_env="TRANSFORM_MOCK")
app.add_middleware(
    InferenceGuard,
    service=SERVICE,
    timeout=60.0,
    max_body_bytes=4 * ((MAX_IMAGE_BYTES + 2) // 3) + 256 * 1024,
)


@app.post("/infer")
@responses.inference_errors(SERVICE)
async def infer(payload: dict[str, object]) -> dict[str, object]:
    if MOCK:
        return responses.mock_completed(
            SERVICE,
            role="thumbnail",
            content_type="image/jpeg",
        )

    job_id = str(payload.get("job_id", "unknown"))
    input_urls = payload.get("input_urls", [])
    options = payload.get("options", {})
    processing = payload.get("processing", {})

    if not isinstance(input_urls, list):
        input_urls = []
    if not isinstance(options, dict):
        options = {}
    if not isinstance(processing, dict):
        processing = {}

    result = await make_thumbnail(
        input_urls,
        options,
        processing,
        job_id,
        image_base64=payload.get("image_base64"),
    )

    return responses.completed(SERVICE, **result)
