"""vlm-service — vision inference worker (Ollama in F1, vLLM in F2)."""

from __future__ import annotations

from brain_shared import image_inference, responses
from brain_shared.app_factory import create_worker_app

from src.ollama_client import InvalidVisionOutput, analyze

SERVICE = "vlm-service"
app, MOCK = create_worker_app(service=SERVICE, mock_env="VLM_MOCK")
image_inference.guard(app, SERVICE)


def _mock_result(task: str) -> dict[str, object]:
    if task == "moderation":
        return responses.failed(SERVICE, "Mock cannot assess moderation", mock=True)
    return responses.mock_completed(SERVICE, labels=[])


@app.post("/infer")
@responses.inference_errors(SERVICE)
async def infer(payload: dict[str, object]) -> dict[str, object]:
    task = str(payload.get("task", "labels"))
    locale = str(payload.get("locale", "tr"))
    model = payload.get("model")
    ollama_model = payload.get("ollama_model")
    instruction_raw = payload.get("instruction")
    instruction = str(instruction_raw) if isinstance(instruction_raw, str) else None

    if task not in ("labels", "moderation"):
        return responses.failed(SERVICE, "Unsupported VLM task")
    if MOCK:
        return _mock_result(task)

    try:
        result = await analyze(
            task,
            locale=locale,
            model=str(model) if model else None,
            ollama_model=str(ollama_model) if ollama_model else None,
            image_base64=image_inference.encoded_image(payload),
            instruction=instruction,
        )
    except InvalidVisionOutput:
        return responses.failed(SERVICE, "INVALID_RESPONSE")
    return responses.completed(SERVICE, model=model, **result)
