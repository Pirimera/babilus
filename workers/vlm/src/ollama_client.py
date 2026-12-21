"""Ollama vision client for the VLM worker (F1 serving stack)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
from brain_shared.media import decode_image_base64, run_media_sync
from brain_shared.ollama_base import OLLAMA_TIMEOUT, OLLAMA_URL
from brain_shared.ollama_base import resolve_model as _resolve_model
from brain_shared.prompt_loader import resolve_vision_prompt
from brain_shared.vision_schema import parse_vision_json
from brain_shared.worker_json import decode_worker_document

from src.label_utils import normalize_labels

_MODEL_MAP = {
    "qwen3-vl": "qwen3-vl:8b-instruct",
    "qwen3-vl-8b": "qwen3-vl:8b-instruct",
    "llava-next-34b": "llava:34b",
}


def resolve_model(requested: str | None) -> str:
    return _resolve_model(
        requested,
        model_map=_MODEL_MAP,
        fallback="qwen3-vl:8b-instruct",
        env_names=("OLLAMA_VLM_MODEL", "OLLAMA_MODEL"),
    )


def _model_request(tag: str, prompt: str, image_base64: str) -> bytes:
    # Validate the image before forwarding, even if the internal endpoint is
    # called directly. Keep large JSON serialization off the event loop.
    decode_image_base64(image_base64)
    return json.dumps(
        {
            "model": tag,
            "messages": [{"role": "user", "content": prompt, "images": [image_base64]}],
            "stream": False,
            "think": False,
        }
    ).encode()


class InvalidVisionOutput(ValueError):
    """The model returned no usable result for the requested task."""


def _parse_task_result(task: str, text: str) -> dict[str, object]:
    data = parse_vision_json(task, text)
    return {task: normalize_labels(data) if task == "labels" else data}


async def analyze(
    task: str,
    *,
    image_base64: str,
    locale: str = "tr",
    model: str | None = None,
    instruction: str | None = None,
) -> dict[str, object]:
    if task not in ("labels", "moderation"):
        raise ValueError("Unsupported VLM task")

    prompt = (
        instruction.strip()
        if isinstance(instruction, str) and instruction.strip()
        else resolve_vision_prompt(task, locale, anchor=Path(__file__))
    )
    body = await run_media_sync(
        _model_request, resolve_model(model), prompt, image_base64
    )

    async with httpx.AsyncClient(timeout=OLLAMA_TIMEOUT) as client:
        response = await client.post(
            f"{OLLAMA_URL.rstrip('/')}/api/chat",
            content=body,
            headers={"Content-Type": "application/json"},
        )
        response.raise_for_status()
        try:
            document = decode_worker_document(response.content)
            if (
                not isinstance(document, dict)
                or document.get("error") is not None
                or document.get("done", True) is not True
                or document.get("done_reason", "stop") != "stop"
            ):
                raise ValueError("Incomplete vision result")
            return _parse_task_result(task, document["message"]["content"])
        except (ValueError, KeyError, TypeError):
            raise InvalidVisionOutput("Invalid model output") from None
