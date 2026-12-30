"""One checked image, one prompt and one strictly validated result."""

from __future__ import annotations

import os
from pathlib import Path
from types import ModuleType

import httpx
from babilus_shared.media import run_media_sync
from babilus_shared.prompt_loader import resolve_vision_prompt
from babilus_shared.vision_schema import parse_vision_json
from babilus_shared.worker_json import decode_worker_document

from src import ollama_client, vllm_client
from src.label_utils import normalize_labels

_ENGINES = {engine.NAME: engine for engine in (ollama_client, vllm_client)}


class InvalidVisionOutput(ValueError):
    """The model returned no usable result for the requested task."""


def select_engine(name: str | None) -> ModuleType:
    """Strict: an unavailable engine fails the request instead of using another one."""
    engine = _ENGINES.get((name or ollama_client.NAME).strip().lower())
    if engine is None:
        raise ValueError("VLM_ENGINE must be ollama or vllm")
    return engine


# A wrong setting stops the worker at startup.
ENGINE = select_engine(os.environ.get("VLM_ENGINE"))


def _parse_task_result(task: str, text: str) -> dict[str, object]:
    data = parse_vision_json(task, text)
    return {task: normalize_labels(data) if task == "labels" else data}


async def analyze(
    task: str,
    *,
    image_base64: str,
    locale: str = "tr",
    model: str | None = None,
    ollama_model: str | None = None,
    instruction: str | None = None,
) -> dict[str, object]:
    if task not in ("labels", "moderation"):
        raise ValueError("Unsupported VLM task")

    prompt = (
        instruction.strip()
        if isinstance(instruction, str) and instruction.strip()
        else resolve_vision_prompt(task, locale, anchor=Path(__file__))
    )
    # Keep decoding and large JSON serialization off the event loop.
    body = await run_media_sync(
        lambda: ENGINE.request(
            prompt, image_base64, task=task, model=model, ollama_model=ollama_model
        )
    )

    async with httpx.AsyncClient(timeout=ENGINE.TIMEOUT) as client:
        response = await client.post(
            ENGINE.URL, content=body, headers={"Content-Type": "application/json"}
        )
        response.raise_for_status()
        try:
            document = decode_worker_document(response.content)
            if not isinstance(document, dict) or document.get("error") is not None:
                raise ValueError("Failed vision result")
            return _parse_task_result(task, ENGINE.content(document))
        except (ValueError, KeyError, TypeError):
            raise InvalidVisionOutput("Invalid model output") from None
