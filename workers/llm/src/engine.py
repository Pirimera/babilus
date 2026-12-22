"""Local text engine selection for both synchronous and streamed inference."""

from __future__ import annotations

import os
from typing import Protocol

import httpx

from src import ollama_client, vllm_client
from src.generation import Completion, Emit, Generation, Usage


class Engine(Protocol):
    NAME: str

    async def generate(
        self, client: httpx.AsyncClient, request: Generation
    ) -> tuple[str, Usage]: ...

    async def stream(
        self, client: httpx.AsyncClient, request: Generation, emit: Emit
    ) -> Completion: ...


def engine_mode() -> str:
    return os.environ.get("LLM_ENGINE", "ollama").strip().lower()


async def resolve_engine(client: httpx.AsyncClient, model: str | None) -> Engine:
    # This model exists on the vLLM server only. Never answer with another one.
    if vllm_client.owns(model):
        return vllm_client
    mode = engine_mode()
    # Strict: an unavailable server fails the request, so the gateway can try the
    # next authorized route. Only auto may choose Ollama instead.
    if mode == "vllm":
        return vllm_client
    if mode != "ollama" and await vllm_client.serves(client, model):
        return vllm_client
    return ollama_client
