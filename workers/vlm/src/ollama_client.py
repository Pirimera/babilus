"""Ollama chat requests with one image."""

from __future__ import annotations

import json

from babilus_shared.media import decode_image_base64
from babilus_shared.ollama_base import OLLAMA_TIMEOUT, OLLAMA_URL, resolve_model

NAME = "ollama"
URL = f"{OLLAMA_URL.rstrip('/')}/api/chat"
TIMEOUT = OLLAMA_TIMEOUT
_MODEL_ENV = ("OLLAMA_VLM_MODEL", "OLLAMA_MODEL")


def request(
    prompt: str,
    image_base64: str,
    *,
    task: str,
    model: str | None,
    ollama_model: str | None,
) -> bytes:
    del task  # Ollama uses the task-specific prompt for both vision tasks.
    # Validate the image before forwarding, even if the internal endpoint is
    # called directly.
    decode_image_base64(image_base64)
    return json.dumps(
        {
            "model": resolve_model(ollama_model, model, env_names=_MODEL_ENV),
            "messages": [{"role": "user", "content": prompt, "images": [image_base64]}],
            "stream": False,
            "think": False,
        }
    ).encode()


def content(document: dict[str, object]) -> object:
    if (
        document.get("done", True) is not True
        or document.get("done_reason", "stop") != "stop"
    ):
        raise ValueError("Incomplete vision result")
    message = document["message"]
    if not isinstance(message, dict):
        raise TypeError("Invalid vision message")
    return message["content"]
