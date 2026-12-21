"""Image generation is unavailable until a real inference engine is integrated."""

from __future__ import annotations

from brain_shared import responses
from brain_shared.app_factory import create_worker_app

SERVICE = "image-gen-service"
app, MOCK = create_worker_app(
    service=SERVICE,
    mock_env="IMAGE_GEN_MOCK",
    ready_extra=lambda: {"ready": False, "engine": None},
)


@app.post("/infer")
@responses.inference_errors(SERVICE)
async def infer(payload: dict[str, object]) -> dict[str, object]:
    return responses.failed(SERVICE, "IMAGE_GENERATION_UNAVAILABLE", mock=MOCK)
