"""LLM worker tests (mock path + model resolution)."""

import asyncio
import json
from typing import Any

import httpx
import pytest
from brain_shared.ollama_base import resolve_model
from fastapi.testclient import TestClient
from src import main
from src.main import app

client = TestClient(app)


def test_infer_mock_returns_output() -> None:
    response = client.post("/infer", json={"task": "rewrite", "input": "merhaba"})
    body = response.json()
    assert body["status"] == "completed"
    assert body["output"].startswith("[llm-mock:rewrite]")


def test_ollama_defaults_apply_only_without_an_explicit_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    with pytest.raises(ValueError, match="No model selected"):
        resolve_model(None, " ")
    monkeypatch.setenv("OLLAMA_MODEL", "default:latest")
    assert resolve_model(None, None) == "default:latest"
    assert resolve_model(None, "custom:7b") == "custom:7b"
    assert resolve_model("site:7b", "registered-id") == "site:7b"


@pytest.mark.parametrize(
    ("mode", "requested", "target", "status"),
    [
        ("ollama", "registered-id", "registered:7b", 200),
        ("ollama", "custom:7b", "custom:7b", 200),
        # Other engines serve the registered ID itself.
        ("vllm", "registered-id", "registered-id", 200),
        ("vllm", "private-model", "private-model", 404),
        # A model of the managed server ignores the site-wide engine setting.
        ("ollama", "vllm:lab/model", "lab/model", 200),
        ("ollama", "vllm:lab/model", "lab/model", 404),
    ],
)
def test_worker_sends_only_the_selected_model(
    mode: str,
    requested: str,
    target: str,
    status: int,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    monkeypatch.setenv("LLM_ENGINE", mode)
    monkeypatch.setenv("OLLAMA_MODEL", "default:latest")
    calls: list[tuple[str, str, str]] = []

    def serve(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200)
        payload = json.loads(request.content) if request.content else {}
        calls.append((request.method, request.url.path, payload.get("model", "")))
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "unrelated-model"}]})
        if status == 404:
            return httpx.Response(404, json={"error": f"Model {requested} unavailable"})
        if request.url.path == "/api/generate":
            return httpx.Response(200, json={"response": "answer"})
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "answer"}}]}
        )

    async_client = httpx.AsyncClient

    def mock_client(**kwargs: Any) -> httpx.AsyncClient:
        return async_client(transport=httpx.MockTransport(serve), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", mock_client)
    with TestClient(app) as worker:
        body = {"input": "test", "model": requested}
        if requested == "registered-id":
            body["ollama_model"] = "registered:7b"
        response = worker.post("/infer", json=body)
    local = mode == "ollama" and not requested.startswith("vllm:")
    endpoint = "/api/generate" if local else "/v1/chat/completions"
    assert calls == [("POST", endpoint, target)]
    body = response.json()
    if status == 404:
        assert body["status"] == "failed"
        assert requested not in response.text
        assert requested not in caplog.text
    else:
        assert body["status"] == "completed"
        assert body["model"] == requested
        assert body["output"] == "answer"


@pytest.mark.parametrize("stall", ["/health", "/v1/chat/completions"])
def test_buffered_inference_budget_includes_engine_probe(
    stall: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    monkeypatch.setenv("LLM_ENGINE", "vllm")
    cancelled = []

    async def serve(request: httpx.Request) -> httpx.Response:
        if request.url.path == stall:
            try:
                await asyncio.Future()
            finally:
                cancelled.append(request.url.path)
        return httpx.Response(200)

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as pool:
            monkeypatch.setattr(main.app.state, "client", pool, raising=False)
            response = await main.infer(
                {"input": "private", "model": "m", "timeout_seconds": 0.03}
            )
            assert response == {
                "status": "failed",
                "service": "llm-service",
                "error": "Inference failed",
            }
            assert cancelled == [stall]

    asyncio.run(asyncio.wait_for(run(), timeout=2))


@pytest.mark.parametrize("stall", ["/health", "/v1/chat/completions"])
def test_health_remains_responsive_during_concurrent_inference(
    stall: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    monkeypatch.setenv("LLM_ENGINE", "auto")

    async def run() -> None:
        release = asyncio.Event()
        all_waiting = asyncio.Event()
        active = 0
        load = 8

        async def serve(request: httpx.Request) -> httpx.Response:
            nonlocal active
            if request.url.path == stall:
                active += 1
                if active == load:
                    all_waiting.set()
                await release.wait()
            if request.url.path == "/health":
                return httpx.Response(200)
            return httpx.Response(
                200, json={"choices": [{"message": {"content": "done"}}]}
            )

        async with (
            httpx.AsyncClient(transport=httpx.MockTransport(serve)) as pool,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://worker"
            ) as http,
        ):
            monkeypatch.setattr(app.state, "client", pool, raising=False)
            jobs = [
                asyncio.create_task(
                    http.post("/infer", json={"input": "prompt", "model": "m"})
                )
                for _ in range(load)
            ]
            try:
                await all_waiting.wait()
                assert (await http.get("/health")).json()["status"] == "ok"
                assert (await http.get("/ready")).json()["ready"] is True
                assert all(not job.done() for job in jobs)
            finally:
                release.set()
                responses = await asyncio.gather(*jobs)
            assert all(response.json()["output"] == "done" for response in responses)

    asyncio.run(asyncio.wait_for(run(), timeout=3))
