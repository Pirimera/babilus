"""LLM streaming, shared transport and explicit terminal frame tests."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from src import main, ollama_client
from src.generation import Generation


class Chunks(httpx.AsyncByteStream):
    def __init__(self, *chunks: bytes) -> None:
        self.chunks = chunks
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self.chunks:
            yield chunk

    async def aclose(self) -> None:
        self.closed = True


def frames(response: httpx.Response) -> list[dict[str, object]]:
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/x-ndjson"
    assert response.content.endswith(b"\n")
    return [json.loads(line) for line in response.content.splitlines()]


def test_mock_stream_contract_and_timeout_validation() -> None:
    with TestClient(main.app) as worker:
        schema = worker.get("/openapi.json").json()
        path = schema["paths"]["/infer/stream"]
        assert "application/x-ndjson" in path["post"]["responses"]["200"]["content"]
        body = {"model": "requested", "task": "rewrite", "input": "ışık"}
        response = worker.post("/infer/stream", json=body)
        assert frames(response) == [
            {"content": "[llm-mock:rewrite] ışık"},
            {
                "done": True,
                "model": "requested",
                "finish_reason": "stop",
                "usage": None,
            },
        ]
        assert "ışık".encode() in response.content
        for invalid in (0, -5, True, "oops"):
            failed = worker.post("/infer/stream", json={"timeout_seconds": invalid})
            assert failed.status_code == 422
            assert failed.json() == {"detail": "Invalid worker request"}


@pytest.mark.parametrize("mode", ["ollama", "vllm"])
def test_stream_uses_real_deltas_and_one_http_pool(
    mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    monkeypatch.setenv("LLM_ENGINE", mode)
    clients = []
    requests = []
    if mode == "ollama":
        chunks = Chunks(
            b'{"response":"<think>a","done":false}\n',
            b'{"thinking":"ignored","response":"</think> \xc4',
            b'\xb1\\n","done":false}\r\n',
            b'{"response":"!","done":true,"done_reason":"length","prompt_eval_count":2,"eval_count":3}\n',
        )
    else:
        chunks = Chunks(
            b': keepalive\n\ndata: {"choices":[{"delta":{"role":"assistant","reasoning_content":"ignored"}}]}\n\n',
            b'data: {"choices":[{"delta":{"content":"<think>a"}}]}\n\n',
            b'data: {"choices":[{"delta":{"content":"</think> \xc4',
            b'\xb1\\n"}}]}\n\ndata: {"choices":[{"delta":{"content":"!"},"finish_reason":"length"}]}\n\n',
            b'data: {"choices":[],"usage":{"prompt_tokens":2,"completion_tokens":3}}\n\n',
            b"data: [DONE]\n\n",
        )

    def serve(request: httpx.Request) -> httpx.Response:
        assert "cookie" not in request.headers
        if request.url.path == "/health":
            return httpx.Response(200, headers={"set-cookie": "health=secret; Path=/"})
        payload = json.loads(request.content)
        requests.append(payload)
        if payload["stream"]:
            return httpx.Response(200, stream=chunks)
        return httpx.Response(
            200,
            headers={"set-cookie": "engine=secret; Path=/"},
            json={
                "response": "answer",
                "choices": [{"message": {"content": "answer"}}],
            },
        )

    async_client = httpx.AsyncClient

    def pooled(**kwargs: Any) -> httpx.AsyncClient:
        client = async_client(transport=httpx.MockTransport(serve), **kwargs)
        clients.append(client)
        return client

    monkeypatch.setattr(httpx, "AsyncClient", pooled)
    body = {
        "model": "registered-id",
        "ollama_model": "registered:7b",
        "options": {
            "max_tokens": 45,
            "temperature": 0.25,
            "format": "json",
            "messages": [
                {"role": "system", "content": "system"},
                {"role": "user", "content": "hello"},
            ],
        },
    }
    with TestClient(main.app) as worker:
        assert worker.post("/infer", json=body).json()["output"] == "answer"
        response = worker.post("/infer/stream", json=body)
        assert frames(response) == [
            {"content": "<think>a"},
            {"content": "</think> ı\n"},
            {"content": "!"},
            {
                "done": True,
                "model": "registered-id",
                "finish_reason": "length",
                "usage": {
                    "input_tokens": 2,
                    "output_tokens": 3,
                    "total_tokens": 5,
                    "meter": "provider",
                },
            },
        ]
        assert len(clients) == 1 and not clients[0].is_closed
        assert chunks.closed
    assert clients[0].is_closed
    sync, streamed = requests
    assert sync.pop("stream") is False
    assert streamed.pop("stream") is True
    if mode == "ollama":
        assert sync["model"] == "registered:7b"
        assert sync["prompt"] == "system\n\nhello"
        assert sync["options"]["num_predict"] == 45
        assert sync["format"] == "json"
    else:
        assert streamed.pop("stream_options") == {"include_usage": True}
        assert sync["model"] == "registered-id"
        assert sync["temperature"] == 0.25
        assert sync["messages"] == body["options"]["messages"]
    assert sync == streamed


def test_only_a_gateway_schema_replaces_the_json_format() -> None:
    schema = {"type": "object", "required": ["findings"]}

    def sent(**payload: Any) -> object:
        request = Generation.from_payload({"model": "m", "prompt": "p", **payload})
        return ollama_client._payload(request, stream=False).get("format")

    json_mode = {"response_format": "json"}
    assert sent(options=json_mode, response_schema=schema) == schema
    assert sent(options=json_mode) == "json"
    # Clients of the text routes fill in options.
    assert sent(options={**json_mode, "response_schema": schema}) == "json"
    assert sent(options={"response_format": schema}) is None


@pytest.mark.parametrize("stream", [False, True])
def test_only_schema_constrained_reviews_use_greedy_decoding(stream: bool) -> None:
    schema = {"type": "object", "required": ["findings"]}

    def options(**fields: Any) -> object:
        request = Generation.from_payload({"model": "m", "prompt": "p", **fields})
        return ollama_client._payload(request, stream=stream)["options"]

    mode = {"response_format": "json", "max_tokens": 80, "temperature": 1}
    default = {"num_predict": 80}
    assert options(options=mode, response_schema=schema) == {
        **default,
        "temperature": 0,
    }
    assert options(options={**mode, "response_schema": schema}) == default
    assert options(options=mode, response_schema=schema, thinking=True) == default
    assert options(options={"max_tokens": 80}, response_schema=schema) == default


@pytest.mark.parametrize(
    ("mode", "data"),
    [
        ("ollama", b'{"model":"unexpected","response":"private","done":true}\n'),
        (
            "vllm",
            b'data: {"model":"unexpected","choices":[{"delta":{"content":"private"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n',
        ),
        ("ollama", b'{"response":["private"],"done":true}\n'),
        ("vllm", b'data: {"choices":[{"delta":["private"]}]}\n\n'),
        ("ollama", b'{"response":"partial","done":false}\n'),
        ("ollama", b'{"error":"private"}\n'),
        ("ollama", b'{"done":true,"done_reason":"load"}\n'),
        ("ollama", b"x" * (1024 * 1024 + 1)),
        ("vllm", b'data: {"choices":[{"finish_reason":"stop"}]}\n\n'),
        ("vllm", b"data: [DONE]\n\n"),
        ("vllm", b'data: {"error":"private"}\n\ndata: [DONE]\n\n'),
        ("vllm", b'data: {"choices":[{"finish_reason":"error"}]}\n\ndata: [DONE]\n\n'),
    ],
    ids=[
        "unexpected-ollama-model",
        "unexpected-vllm-model",
        "invalid-ollama-content",
        "invalid-vllm-delta",
        "truncated",
        "error",
        "load",
        "oversize",
        "no-done",
        "no-finish",
        "sse-error",
        "bad-finish",
    ],
)
def test_stream_failure_never_emits_done_or_internals(
    mode: str,
    data: bytes,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    monkeypatch.setenv("LLM_ENGINE", mode)
    chunks = Chunks(data)

    def serve(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200)
        return httpx.Response(200, stream=chunks)

    async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: async_client(transport=httpx.MockTransport(serve), **kwargs),
    )
    with TestClient(main.app) as worker:
        response = worker.post("/infer/stream", json={"input": "private", "model": "m"})
        output = frames(response)
        assert output[-1] == {"error": "INFERENCE_FAILED"}
        assert all("done" not in frame for frame in output)
        assert "private" not in response.text
        assert "private" not in caplog.text
        assert chunks.closed


def test_unexpected_engine_error_is_private_in_both_transports(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    class EngineFailure(Exception):
        pass

    async def fail(_client: httpx.AsyncClient) -> None:
        raise EngineFailure("private-engine-details")

    monkeypatch.setattr(main, "MOCK", False)
    monkeypatch.setattr(main, "resolve_engine", fail)
    with TestClient(main.app) as worker:
        sync = worker.post("/infer", json={"input": "private", "model": "m"})
        stream = worker.post("/infer/stream", json={"input": "private", "model": "m"})
    assert sync.json() == {
        "service": main.SERVICE,
        "status": "failed",
        "error": "Inference failed",
    }
    assert frames(stream) == [{"error": "INFERENCE_FAILED"}]
    assert "private" not in caplog.text
    assert "EngineFailure" not in caplog.text


@pytest.mark.parametrize(
    "stop",
    ["disconnect", "blocked-send", "send-error", "cancel", "timeout", "timeout-send"],
)
def test_stream_releases_upstream_during_generation(
    stop: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    monkeypatch.setenv("LLM_ENGINE", "ollama")

    async def run() -> None:
        stalled = asyncio.Event()
        sent = []
        reads = []

        class Paused(Chunks):
            async def __aiter__(self) -> AsyncIterator[bytes]:
                if stop in ("blocked-send", "send-error", "timeout-send"):
                    yield b'{"response":"first","done":false}\n'
                    reads.append("read ahead")
                stalled.set()
                await asyncio.Future()

        chunks = Paused()
        transport = httpx.MockTransport(
            lambda request: httpx.Response(200, stream=chunks)
        )

        async def receive() -> dict[str, str]:
            if stop in ("disconnect", "blocked-send"):
                await stalled.wait()
                return {"type": "http.disconnect"}
            await asyncio.Future()

        async def send(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.body":
                sent.append(json.loads(message["body"]))
                if stop in ("blocked-send", "timeout-send"):
                    stalled.set()
                    await asyncio.Future()
                if stop == "send-error":
                    raise BrokenPipeError

        async with httpx.AsyncClient(transport=transport) as client:
            monkeypatch.setattr(main.app.state, "client", client, raising=False)
            response = await main.infer_stream(
                {
                    "model": "m",
                    "timeout_seconds": 0.03 if stop.startswith("timeout") else 5,
                }
            )
            task = asyncio.create_task(
                response(
                    {"type": "http", "asgi": {"spec_version": "2.4"}}, receive, send
                )
            )
            if stop == "cancel":
                await stalled.wait()
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                await task
            assert chunks.closed
            assert not reads
            if stop == "timeout":
                assert sent == [{"error": "INFERENCE_FAILED"}]
            elif stop == "timeout-send":
                assert sent[0] == {"content": "first"}
                assert all("done" not in frame for frame in sent)
            elif stop in ("blocked-send", "send-error"):
                assert sent == [{"content": "first"}]
            else:
                assert not sent

    asyncio.run(asyncio.wait_for(run(), timeout=2))


@pytest.mark.parametrize("first", ["timeout", "send-error"])
def test_second_interruption_does_not_stop_engine_cleanup(
    first: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "MOCK", False)
    monkeypatch.setenv("LLM_ENGINE", "ollama")

    async def run() -> None:
        closing = asyncio.Event()

        class SlowClose(Chunks):
            async def __aiter__(self) -> AsyncIterator[bytes]:
                if first == "send-error":
                    yield b'{"response":"first","done":false}\n'
                await asyncio.Future()

            async def aclose(self) -> None:
                closing.set()
                await asyncio.sleep(0.05)
                self.closed = True

        chunks = SlowClose()
        transport = httpx.MockTransport(
            lambda request: httpx.Response(200, stream=chunks)
        )

        async def receive() -> dict[str, str]:
            # The caller leaves while the first interruption is being handled.
            await closing.wait()
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.body" and first == "send-error":
                raise BrokenPipeError

        async with httpx.AsyncClient(transport=transport) as client:
            monkeypatch.setattr(main.app.state, "client", client, raising=False)
            response = await main.infer_stream(
                {"model": "m", "timeout_seconds": 0.03 if first == "timeout" else 5}
            )
            await response(
                {"type": "http", "asgi": {"spec_version": "2.4"}}, receive, send
            )
            assert chunks.closed

    asyncio.run(asyncio.wait_for(run(), timeout=2))
