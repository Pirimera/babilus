"""LLM worker tests (mock path + model resolution)."""

import asyncio
import json
from typing import Any

import httpx
import pytest
from babilus_shared.ollama_base import resolve_model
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
            return httpx.Response(200, json={"response": "answer", "model": "actual"})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "answer"}}], "model": "actual"},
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
        # The gateway compares this name before it credits a pinned model.
        assert body["engine_model"] == "actual"


@pytest.mark.parametrize("outage", ["refused", "unavailable"])
@pytest.mark.parametrize("mode", ["vllm", "auto"])
def test_only_auto_mode_replaces_an_unavailable_vllm_server(
    mode: str, outage: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    monkeypatch.setenv("LLM_ENGINE", mode)
    calls: list[str] = []

    def serve(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/api/generate":
            if json.loads(request.content)["stream"]:
                return httpx.Response(
                    200, json={"response": "local", "done": True, "done_reason": "stop"}
                )
            return httpx.Response(200, json={"response": "local"})
        if outage == "refused":
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(503)

    async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: async_client(transport=httpx.MockTransport(serve), **kwargs),
    )
    body = {"input": "test", "model": "registered-id", "ollama_model": "registered:7b"}
    with TestClient(app) as worker:
        buffered = worker.post("/infer", json=body).json()
        streamed = worker.post("/infer/stream", json=body)
    frames = [json.loads(line) for line in streamed.content.splitlines()]
    if mode == "vllm":
        assert buffered["status"] == "failed"
        assert frames == [{"error": "INFERENCE_FAILED"}]
        assert calls == ["/v1/chat/completions"] * 2
    else:
        assert buffered["output"] == "local"
        assert frames[0] == {"content": "local"}
        assert frames[-1]["done"] is True
        assert calls == ["/v1/models", "/api/generate"] * 2


@pytest.mark.parametrize(
    ("listing", "engine"),
    [
        ({"data": [{"id": "other"}, {"id": "registered-id"}]}, "vllm"),
        # A healthy server with another model must not receive this request.
        ({"data": [{"id": "lab/other"}]}, "ollama"),
        ({"data": []}, "ollama"),
        ({"data": None}, "ollama"),
        ({"data": ["registered-id"]}, "ollama"),
        ([], "ollama"),
        ("not json", "ollama"),
    ],
)
def test_auto_mode_uses_vllm_only_for_a_model_it_serves(
    listing: object, engine: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    monkeypatch.setenv("LLM_ENGINE", "auto")
    calls: list[str] = []

    def serve(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/v1/models":
            if isinstance(listing, str):
                return httpx.Response(200, text=listing)
            return httpx.Response(200, json=listing)
        if request.url.path == "/api/generate":
            return httpx.Response(200, json={"response": "answer", "model": "actual"})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "answer"}}], "model": "actual"},
        )

    async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: async_client(transport=httpx.MockTransport(serve), **kwargs),
    )
    body = {"input": "test", "model": "registered-id", "ollama_model": "registered:7b"}
    with TestClient(app) as worker:
        response = worker.post("/infer", json=body).json()
    assert (response["output"], response["engine"]) == ("answer", engine)
    endpoint = "/v1/chat/completions" if engine == "vllm" else "/api/generate"
    assert calls == ["/v1/models", endpoint]


@pytest.mark.parametrize("stall", ["/v1/models", "/v1/chat/completions"])
def test_buffered_inference_budget_includes_engine_probe(
    stall: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    monkeypatch.setenv("LLM_ENGINE", "auto")
    cancelled = []

    async def serve(request: httpx.Request) -> httpx.Response:
        if request.url.path == stall:
            try:
                await asyncio.Future()
            finally:
                cancelled.append(request.url.path)
        return httpx.Response(200, json={"data": [{"id": "m"}]})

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


@pytest.mark.parametrize("stall", ["/v1/models", "/v1/chat/completions"])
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
            if request.url.path == "/v1/models":
                return httpx.Response(200, json={"data": [{"id": "m"}]})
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


THOUGHT = "private thinking"


@pytest.mark.parametrize("engine", ["ollama", "vllm"])
@pytest.mark.parametrize(
    ("text", "reasoning", "finish", "output", "code"),
    [
        ("{}", THOUGHT, "stop", "{}", None),
        (f"<think>{THOUGHT}</think>{{}}", None, "stop", "{}", None),
        # The opening marker can be part of the prompt.
        (f"{THOUGHT}</think>{{}}", None, "stop", "{}", None),
        ("{}", None, "stop", None, "THINKING_UNAVAILABLE"),
        (THOUGHT, " ", "stop", None, "THINKING_UNAVAILABLE"),
        ("", THOUGHT, "length", None, "OUTPUT_LIMIT_REACHED"),
        (THOUGHT, None, "length", None, "OUTPUT_LIMIT_REACHED"),
        (None, None, "", None, "THINKING_UNAVAILABLE"),
    ],
)
def test_thinking_needs_proof_and_stays_in_the_worker(
    engine: str,
    text: str | None,
    reasoning: str | None,
    finish: str,
    output: str | None,
    code: str | None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    monkeypatch.setenv("LLM_ENGINE", engine)
    sent: list[dict[str, Any]] = []

    def serve(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        # The time limit of the request applies, not the shorter one of the client.
        assert request.extensions["timeout"]["read"] is None
        if text is None:
            error = '"m" does not support thinking'
            status = 400 if engine == "ollama" else 200
            choices = [{"message": {"content": "{}"}, "finish_reason": "stop"}]
            return httpx.Response(status, json={"error": error, "choices": choices})
        message = {"content": text, "reasoning": reasoning}
        return httpx.Response(
            200,
            json={
                "model": "m",
                "response": text,
                "thinking": reasoning,
                "done_reason": finish,
                "choices": [{"message": message, "finish_reason": finish}],
            },
        )

    async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: async_client(transport=httpx.MockTransport(serve), **kwargs),
    )
    body = {
        "input": "test",
        "model": "m",
        "thinking": True,
        "timeout_seconds": 300,
        "options": {"max_tokens": 2048, "response_format": "json"},
        "response_schema": {"type": "object"},
    }
    with TestClient(app) as worker:
        response = worker.post("/infer", json=body)
        # Neither a stream nor a request without a time limit is supported.
        assert worker.post("/infer/stream", json=body).status_code == 422
        del body["timeout_seconds"]
        assert worker.post("/infer", json=body).json()["status"] == "failed"
    (payload,) = sent
    if engine == "ollama":
        assert payload["think"] is True and payload["format"] == {"type": "object"}
    else:
        assert payload["chat_template_kwargs"] == {"enable_thinking": True}
        assert "response_format" not in payload
    data = response.json()
    if code:
        assert (data["status"], data["code"]) == ("failed", code)
    else:
        assert (data["output"], data["thinking"]) == (output, True)
    assert THOUGHT not in response.text + caplog.text
