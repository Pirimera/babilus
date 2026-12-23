"""ocr-service — text extraction from images (Tesseract in F1)."""

from __future__ import annotations

from babilus_shared import image_inference, responses
from babilus_shared.app_factory import create_worker_app
from babilus_shared.media import decode_image_base64, run_media_sync

from src.ocr_engine import extract_text

SERVICE = "ocr-service"
app, MOCK = create_worker_app(service=SERVICE, mock_env="OCR_MOCK")
image_inference.guard(app, SERVICE)


@app.post("/infer")
@responses.inference_errors(SERVICE)
async def infer(payload: dict[str, object]) -> dict[str, object]:
    if MOCK:
        return responses.mock_completed(SERVICE, text=[])

    source = await run_media_sync(
        decode_image_base64, image_inference.encoded_image(payload), allow_pdf=True
    )
    text = await extract_text(source, str(payload.get("locale", "tr")))
    return responses.completed(SERVICE, text=text)
