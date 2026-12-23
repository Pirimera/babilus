"""face-service — face detection (OpenCV F1; TR celebrity index F2)."""

from __future__ import annotations

from babilus_shared import image_inference, responses
from babilus_shared.app_factory import create_worker_app
from babilus_shared.media import decode_image_base64, run_media_sync

from src import models
from src.celebrity_index import index_file, load_index
from src.detect import detect_faces

SERVICE = "face-service"


def _ready_extra() -> dict[str, object]:
    if not MOCK:
        models.load()
    index = load_index()
    return {
        "celebrity_entries": len(index.get("entries", [])),
        "index_path": str(index_file()),
    }


app, MOCK = create_worker_app(
    service=SERVICE,
    mock_env="FACE_MOCK",
    ready_extra=_ready_extra,
)
image_inference.guard(app, SERVICE)


@app.post("/infer")
@responses.inference_errors(SERVICE)
async def infer(payload: dict[str, object]) -> dict[str, object]:
    if MOCK:
        return responses.mock_completed(SERVICE, faces=[])

    source = await run_media_sync(
        decode_image_base64, image_inference.encoded_image(payload)
    )
    faces = await run_media_sync(detect_faces, source)
    return responses.completed(SERVICE, faces=faces)
