"""Shared generation inputs and streamed completion metadata."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

Usage = dict[str, int | str] | None
# Text, usage and the model name from the engine's own reply.
Generated = tuple[str, Usage, str | None]
Emit = Callable[[str], Awaitable[None]]


@dataclass(frozen=True)
class Generation:
    prompt: str
    model: str | None
    messages: list[dict[str, str]]
    max_tokens: int
    temperature: float
    json_mode: bool
    # Name in Ollama from the model registry. Other engines use the model ID.
    ollama_model: str | None = None
    # Only Ollama applies it, and only in JSON mode.
    response_schema: dict[str, object] | None = None

    @classmethod
    def from_payload(cls, payload: dict[str, object]) -> Generation:
        options = payload.get("options")
        if not isinstance(options, dict):
            options = {}
        messages = payload.get("messages")
        if not isinstance(messages, list):
            messages = options.get("messages")
        model = payload.get("model")
        ollama_model = payload.get("ollama_model")
        max_tokens = options.get("max_tokens")
        temperature = options.get("temperature")
        fmt = options.get("response_format") or options.get("format")
        # Set by the gateway next to the options, which clients may fill in.
        schema = payload.get("response_schema")
        return cls(
            prompt=str(payload.get("prompt") or payload.get("input", "")),
            model=str(model) if model else None,
            messages=[
                {
                    "role": str(m.get("role", "user")),
                    "content": str(m.get("content", "")),
                }
                for m in messages
                if isinstance(m, dict)
            ]
            if isinstance(messages, list)
            else [],
            max_tokens=max_tokens if isinstance(max_tokens, int) else 1024,
            temperature=float(temperature)
            if isinstance(temperature, (int, float))
            else 0.7,
            json_mode=isinstance(fmt, str) and fmt.strip().lower() == "json",
            ollama_model=str(ollama_model) if ollama_model else None,
            response_schema=schema if isinstance(schema, dict) else None,
        )


@dataclass(frozen=True)
class Completion:
    finish_reason: str
    usage: Usage = None

    def __post_init__(self) -> None:
        if self.finish_reason not in ("stop", "length"):
            raise ValueError("Unsupported completion reason")
