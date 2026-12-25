"""OpenAI-compatible vLLM chat completions client."""

from __future__ import annotations

import json
import os
from contextlib import aclosing
from typing import Any

import httpx
from babilus_shared.stream_frames import sse_data

from src.generation import Completion, Emit, Generated, Generation, Usage

_BASE = os.environ.get("VLLM_LLM_URL", "http://vllm-llm:8000/v1").rstrip("/")
_URL = f"{_BASE}/chat/completions"
_TIMEOUT = float(os.environ.get("VLLM_TIMEOUT", "120"))
NAME = "vllm"
# Routing ID of a model on the managed server, for example vllm:publisher/name.
_PREFIX = "vllm:"


def owns(model: str | None) -> bool:
    return bool(model) and str(model).startswith(_PREFIX)


async def serves(client: httpx.AsyncClient, model: str | None) -> bool:
    """A healthy server can still hold a different model, so ask for this one."""
    if not model:
        return False
    try:
        response = await client.get(f"{_BASE}/models", timeout=5.0)
        if response.status_code != 200:
            return False
        rows = response.json()["data"]
        return any(row["id"] == model for row in rows)
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return False


def _usage_from_openai_payload(payload: dict[str, Any]) -> Usage:
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        return None
    input_tokens = int(usage.get("prompt_tokens") or 0)
    output_tokens = int(usage.get("completion_tokens") or 0)
    if input_tokens <= 0 and output_tokens <= 0:
        total = int(usage.get("total_tokens") or 0)
        if total <= 0:
            return None
        return {
            "input_tokens": total,
            "output_tokens": 0,
            "total_tokens": total,
            "meter": "provider",
        }
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "meter": "provider",
    }


def _payload(request: Generation, *, stream: bool) -> dict[str, object]:
    if not request.model:
        raise ValueError("No model selected")
    # Let an unavailable target fail so the gateway can try the next authorized route.
    payload: dict[str, object] = {
        "model": request.model.removeprefix(_PREFIX),
        "messages": request.messages or [{"role": "user", "content": request.prompt}],
        "max_tokens": request.max_tokens,
        "temperature": request.temperature,
        "stream": stream,
        "chat_template_kwargs": {"enable_thinking": request.thinking},
    }
    # Without a reasoning parser the format would apply from the first token and
    # leave no room to think. The gateway checks the answer in any case.
    if request.json_mode and not request.thinking:
        payload["response_format"] = {"type": "json_object"}
    if stream:
        payload["stream_options"] = {"include_usage": True}
    return payload


async def generate(client: httpx.AsyncClient, request: Generation) -> Generated:
    response = await client.post(
        _URL,
        json=_payload(request, stream=False),
        timeout=None if request.thinking else _TIMEOUT,
    )
    response.raise_for_status()
    data = response.json()
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ValueError("vLLM returned no choices")
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    if not isinstance(message, dict):
        raise TypeError("vLLM choice missing message")
    return (
        request.answer(
            str(message.get("content") or ""),
            message.get("reasoning") or message.get("reasoning_content"),
            choices[0].get("finish_reason"),
        ),
        _usage_from_openai_payload(data),
        data.get("model"),
    )


async def stream(
    client: httpx.AsyncClient, request: Generation, emit: Emit
) -> Completion:
    finish_reason = None
    usage = None
    payload = _payload(request, stream=True)
    async with client.stream("POST", _URL, json=payload, timeout=_TIMEOUT) as response:
        response.raise_for_status()
        async with aclosing(sse_data(response.aiter_bytes())) as events:
            async for event in events:
                if event.strip() == "[DONE]":
                    if finish_reason is None:
                        raise ValueError("Missing vLLM finish reason")
                    return Completion(finish_reason, usage)
                frame = json.loads(event)
                if not isinstance(frame, dict) or "error" in frame:
                    raise ValueError("Invalid vLLM response")
                if "model" in frame and frame["model"] != payload["model"]:
                    raise ValueError("Unexpected vLLM model")
                usage = _usage_from_openai_payload(frame) or usage
                choices = frame.get("choices")
                if choices == [] and isinstance(frame.get("usage"), dict):
                    continue
                if (
                    not isinstance(choices, list)
                    or len(choices) != 1
                    or finish_reason is not None
                ):
                    raise ValueError("Invalid vLLM choices")
                choice = choices[0]
                if not isinstance(choice, dict) or choice.get("index", 0) != 0:
                    raise ValueError("Invalid vLLM choice")
                delta = choice.get("delta", {})
                if not isinstance(delta, dict):
                    raise TypeError("Invalid vLLM delta")
                content = delta.get("content")
                if content is not None and not isinstance(content, str):
                    raise ValueError("Invalid vLLM content")
                if content:
                    await emit(content)
                finish_reason = choice.get("finish_reason")
    raise ValueError("Incomplete vLLM stream")
