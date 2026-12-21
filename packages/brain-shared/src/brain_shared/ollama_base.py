"""Shared Ollama client helpers for LLM/VLM workers."""

from __future__ import annotations

import os
from typing import Any

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://ollama:11434")
OLLAMA_TIMEOUT = float(os.environ.get("OLLAMA_TIMEOUT", "120"))


def resolve_model(
    requested: str | None,
    *,
    model_map: dict[str, str],
    fallback: str,
    env_names: tuple[str, ...] = ("OLLAMA_MODEL",),
) -> str:
    if requested:
        return model_map.get(requested, requested)
    for name in env_names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return fallback


def usage_from_ollama_payload(payload: dict[str, Any]) -> dict[str, int | str] | None:
    input_tokens = int(payload.get("prompt_eval_count") or 0)
    output_tokens = int(payload.get("eval_count") or 0)
    if input_tokens <= 0 and output_tokens <= 0:
        return None
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "meter": "provider",
    }
