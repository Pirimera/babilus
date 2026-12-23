"""vLLM chat completions with one image. The server holds a single vision model."""

from __future__ import annotations

import json
import os

from babilus_shared.media import decode_image_base64, validate_image

NAME = "vllm"
URL = (
    os.environ.get("VLLM_VLM_URL", "http://vllm-vlm:8001/v1").rstrip("/")
    + "/chat/completions"
)
TIMEOUT = float(os.environ.get("VLLM_TIMEOUT", "120"))


def request(
    prompt: str, image_base64: str, *, model: str | None, ollama_model: str | None
) -> bytes:
    del ollama_model  # An Ollama tag has no meaning on this server.
    name = (model or os.environ.get("VLLM_VLM_MODEL", "")).strip()
    if not name:
        raise ValueError("No model selected")
    # The server would fetch a URL itself, so only checked bytes leave this worker.
    mime = validate_image(decode_image_base64(image_base64))
    image = {"url": f"data:{mime};base64,{image_base64}"}
    return json.dumps(
        {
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
