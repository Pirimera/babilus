"""vLLM chat completions with one image. The server holds a single vision model."""

from __future__ import annotations

import json
import os

from babilus_shared.media import decode_image_base64, validate_image
from babilus_shared.vision_schema import MAX_LABELS

NAME = "vllm"
URL = (
    os.environ.get("VLLM_VLM_URL", "http://vllm-vlm:8001/v1").rstrip("/")
    + "/chat/completions"
)
TIMEOUT = float(os.environ.get("VLLM_TIMEOUT", "120"))

# Bound generation as well as validating the complete reply. A runaway label
# list can otherwise occupy the shared vision lease for the entire context.
_LABELS = {
    "type": "array",
    "maxItems": MAX_LABELS,
    "items": {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        },
        "required": ["name"],
        "additionalProperties": False,
    },
}


def request(
    prompt: str,
    image_base64: str,
    *,
    task: str,
    model: str | None,
    ollama_model: str | None,
) -> bytes:
    del ollama_model  # An Ollama tag has no meaning on this server.
    name = (model or os.environ.get("VLLM_VLM_MODEL", "")).strip()
    if not name:
        raise ValueError("No model selected")
    # The server would fetch a URL itself, so only checked bytes leave this worker.
    mime = validate_image(decode_image_base64(image_base64))
    image = {"url": f"data:{mime};base64,{image_base64}"}
    options = {}
    if task == "labels":
        options = {
            "max_tokens": 768,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "labels", "schema": _LABELS},
            },
        }
    return json.dumps(
        {
            **options,
            "model": name,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": image},
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
            "stream": False,
        }
    ).encode()


def content(document: dict[str, object]) -> object:
    choices = document["choices"]
    if not isinstance(choices, list) or len(choices) != 1:
        raise ValueError("Invalid vision choices")
    choice = choices[0]
    if choice["finish_reason"] != "stop":
        raise ValueError("Incomplete vision result")
    return choice["message"]["content"]
