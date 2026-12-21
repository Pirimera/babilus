"""Ollama generate API for registry-selected text models."""

from __future__ import annotations

import json
from contextlib import aclosing

import httpx
from brain_shared.llm_targets import OLLAMA_TAGS
from brain_shared.ollama_base import (
    OLLAMA_TIMEOUT,
    OLLAMA_URL,
    usage_from_ollama_payload,
)
from brain_shared.ollama_base import resolve_model as _resolve_model
from brain_shared.stream_frames import ndjson_lines

from src.generation import Completion, Emit, Generation, Usage

_URL = f"{OLLAMA_URL.rstrip('/')}/api/generate"
NAME = "ollama"


def resolve_model(requested: str | None) -> str:
    return _resolve_model(
        requested,
        model_map=OLLAMA_TAGS,
        fallback="qwen3:30b-a3b",
        env_names=("OLLAMA_MODEL",),
    )


def _payload(request: Generation, *, stream: bool) -> dict[str, object]:
    prompt = request.prompt
    if request.messages:
        parts = [message["content"].strip() for message in request.messages]
        prompt = "\n\n".join(part for part in parts if part)
    payload: dict[str, object] = {
        "model": resolve_model(request.model),
        "prompt": prompt,
        "stream": stream,
        "think": False,
        "options": {"num_predict": request.max_tokens},
    }
    if request.json_mode:
        payload["format"] = "json"
    return payload


async def generate(client: httpx.AsyncClient, request: Generation) -> tuple[str, Usage]:
    response = await client.post(
        _URL, json=_payload(request, stream=False), timeout=OLLAMA_TIMEOUT
    )
    response.raise_for_status()
    data = response.json()
    return str(data.get("response", "")), usage_from_ollama_payload(data)


async def stream(
    client: httpx.AsyncClient, request: Generation, emit: Emit
) -> Completion:
    payload = _payload(request, stream=True)
    target = str(payload["model"])
    async with client.stream(
        "POST", _URL, json=payload, timeout=OLLAMA_TIMEOUT
    ) as response:
        response.raise_for_status()
        async with aclosing(ndjson_lines(response.aiter_bytes())) as lines:
            async for line in lines:
                frame = json.loads(line)
                if not isinstance(frame, dict) or "error" in frame:
                    raise ValueError("Invalid Ollama response")
                if "model" in frame and frame["model"] not in (
                    target,
                    f"{target}:latest",
                ):
                    raise ValueError("Unexpected Ollama model")
                content = frame.get("response", "")
                if not isinstance(content, str):
                    raise TypeError("Invalid Ollama content")
                if content:
                    await emit(content)
                if frame.get("done") is True:
                    return Completion(
                        frame.get("done_reason", "stop"),
                        usage_from_ollama_payload(frame),
                    )
    raise ValueError("Incomplete Ollama stream")
