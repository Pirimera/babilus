"""llm-service — text inference worker (Ollama default, vLLM when promoted)."""

from __future__ import annotations

import asyncio
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from babilus_shared import responses
from babilus_shared.app_factory import create_worker_app
from babilus_shared.text_sanitize import strip_model_thinking
from fastapi import FastAPI, HTTPException

from src.engine import engine_mode, resolve_engine
from src.generation import Completion, Emit, Generation, ThinkingFailure
from src.stream_response import InferenceStream

SERVICE = "llm-service"
app, MOCK = create_worker_app(
    service=SERVICE,
    mock_env="LLM_MOCK",
    ready_extra=lambda: {"engine_mode": engine_mode()},
)
_worker_lifespan = app.router.lifespan_context


async def _drop_cookies(request: httpx.Request) -> None:
    # This client spans independent inference requests and tenants.
    request.headers.pop("cookie", None)


@asynccontextmanager
async def _lifespan(worker: FastAPI) -> AsyncIterator[None]:
    async with (
        _worker_lifespan(worker),
        httpx.AsyncClient(event_hooks={"request": [_drop_cookies]}) as client,
    ):
        worker.state.client = client
        yield


app.router.lifespan_context = _lifespan


def _timeout_seconds(payload: dict[str, object]) -> float | None:
    if "timeout_seconds" not in payload:
        return None
    timeout = payload["timeout_seconds"]
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not 0 < timeout <= sys.float_info.max
    ):
        raise ValueError("Invalid worker request")
    return float(timeout)


def _mock_output(payload: dict[str, object]) -> str:
    return f"[llm-mock:{payload.get('task', 'text')}] {str(payload.get('input', ''))[:160]}"


@app.post("/infer")
@responses.inference_errors(SERVICE)
async def infer(payload: dict[str, object]) -> dict[str, object]:
    if MOCK:
        return responses.mock_completed(
            SERVICE, model=payload.get("model"), output=_mock_output(payload)
        )

    request = Generation.from_payload(payload)
    client = app.state.client
    timeout = _timeout_seconds(payload)
    # The engine clients set no limit of their own for thinking.
    if request.thinking and timeout is None:
        raise ValueError("Invalid worker request")
    try:
        async with asyncio.timeout(timeout):
            engine = await resolve_engine(client, request.model)
            output, usage, answered = await engine.generate(client, request)
    except ThinkingFailure as failure:
        return responses.failed(SERVICE, "Inference failed", code=str(failure))
    response = responses.completed(
        SERVICE,
        model=payload.get("model"),
        output=strip_model_thinking(output),
        engine=engine.NAME,
        # "model" repeats the request. Only this field can show another model.
        engine_model=answered,
    )
    if usage is not None:
        response["usage"] = usage
    if request.thinking:
        # An older image leaves this out, so its answer cannot pass as one with thinking.
        response["thinking"] = True
    return response


@app.post("/infer/stream", response_class=InferenceStream, status_code=200)
async def infer_stream(payload: dict[str, object]) -> InferenceStream:
    try:
        timeout = _timeout_seconds(payload) or 120.0
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid worker request") from None
    request = Generation.from_payload(payload)
    if request.thinking:
        raise HTTPException(status_code=422, detail="Invalid worker request")

    async def run(emit: Emit) -> Completion:
        if MOCK:
            await emit(_mock_output(payload))
            return Completion("stop")
        client = app.state.client
        engine = await resolve_engine(client, request.model)
        return await engine.stream(client, request, emit)

    return InferenceStream(run, model=request.model, timeout_seconds=timeout)
