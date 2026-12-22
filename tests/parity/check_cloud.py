"""Exercise cloud policy, payloads, cache, chat and usage without leaving loopback."""

import asyncio
import json
import time
from email.parser import BytesHeaderParser

import httpx

from tests.fixtures.fixture import HIDDEN, encode
from tests.parity.check_text import (
    ARTICLE,
    TextWorker,
    cache_snapshot,
    patch_policy,
    wait_for_meter,
)
from tests.parity.compare import (
    PATH,
    headers,
    normalize,
    request,
    response_events,
    totals,
)
from tests.parity.environment import CLOUD_PROVIDERS, MODEL, ROLES, gateways

MODELS = {
    "openai": "gpt-4.1",
    "anthropic": "claude-sonnet-4-6",
    "google": "gemini-3.5-flash",
    "deepseek": "deepseek-v4-flash",
    "zai": "glm-4.6",
    "meta": "Llama-4-Scout-17B-16E-Instruct-FP8",
    "moonshot": "kimi-k2.6",
}
OUTPUT = "Merhaba dünya"
USAGE = {"prompt_tokens": 11, "completion_tokens": 5, "total_tokens": 16}
SERVED = "served-v1"
PRIVATE = "never-forward-this"
TEXT = "/v1/text/summarize"


def replies(provider, stream):
    if provider == "google":
        parts = [{"thought": True, "text": HIDDEN}, {"text": OUTPUT}]
        return [
            {
                "modelVersion": SERVED,
                "candidates": [{"content": {"parts": parts}, "finishReason": "STOP"}],
                "usageMetadata": {
                    "promptTokenCount": 11,
                    "candidatesTokenCount": 5,
                    "totalTokenCount": 16,
                },
            }
        ]
    if provider == "anthropic":
        if stream:
            return [
                {
                    "type": "message_start",
                    "message": {"model": SERVED, "usage": {"input_tokens": 11}},
                },
                {
                    "type": "content_block_delta",
                    "delta": {"type": "text_delta", "text": OUTPUT},
                },
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": "end_turn"},
                    "usage": {"output_tokens": 5},
                },
                {"type": "message_stop"},
            ]
        return [
            {
                "model": SERVED,
                "content": [{"type": "text", "text": OUTPUT}],
                "usage": {
                    "input_tokens": 11,
                    "output_tokens": 5,
                    "cache_read_input_tokens": 3,
                },
            }
        ]
    if provider == "meta":
        metrics = [
            {"metric": "num_" + name, "value": USAGE[name]}
            for name in ("prompt_tokens", "completion_tokens")
        ]
        if stream:
            return [
                {
                    "model": SERVED,
                    "event": {
                        "event_type": "complete",
                        "delta": {"type": "text", "text": OUTPUT},
                        "stop_reason": "stop",
                        "metrics": metrics,
                    },
                }
            ]
        return [
            {
                "model": SERVED,
                "completion_message": {"content": {"text": OUTPUT}},
                "metrics": metrics,
            }
        ]
    if stream:
        return [
            {
                "model": SERVED,
                "choices": [{"delta": {"content": OUTPUT}, "finish_reason": "stop"}],
            },
            {"choices": [], "usage": USAGE},
            "[DONE]",
        ]
    return [
        {"model": SERVED, "choices": [{"message": {"content": OUTPUT}}], "usage": USAGE}
    ]


def validate(provider, path, auth, body):
    key = "fixture-" + provider
    field, expected = "authorization", "Bearer " + key
    stream = body.get("stream", False)
    if provider == "google":
        field, expected = "x-goog-api-key", key
        stream = path.endswith(":streamGenerateContent?alt=sse")
        operation = "streamGenerateContent?alt=sse" if stream else "generateContent"
        assert path == f"/google/v1beta/models/{MODELS[provider]}:{operation}"
        assert set(body) == {"contents", "generationConfig"}
        limit = body["generationConfig"]["maxOutputTokens"]
    else:
        assert body["model"] == MODELS[provider]
        openai = provider in ("meta", "openai")
        budget = "max_completion_tokens" if openai else "max_tokens"
        limit = body[budget]
        assert set(body) <= {
            "messages",
            "model",
            budget,
            "stream",
            "stream_options",
            "system",
        }
        if provider == "anthropic":
            field, expected = "x-api-key", key
            assert auth["anthropic-version"] == "2023-06-01"
            assert path == "/anthropic/v1/messages"
        else:
            assert path == f"/{provider}/chat/completions"
        if stream and provider == "openai":
            assert body["stream_options"] == {"include_usage": True}
    assert limit > 0
    assert auth.get_all(field) == [expected]
    assert not any(
        name in auth
        for name in {"authorization", "x-api-key", "x-goog-api-key"} - {field}
    )
    assert "tenant_id" not in body and PRIVATE not in str(body)
    assert key not in str(body) and key not in path
    return stream


class Cloud:
    def __init__(self):
        self.calls = []
        self.errors = []
        self.failure = None

    async def handle(self, reader, writer):
        try:
            first, rest = (await reader.readuntil(b"\r\n\r\n")).split(b"\r\n", 1)
            method, path, _ = first.decode().split()
            assert method == "POST"
            provider = path.split("/")[1]
            auth = BytesHeaderParser().parsebytes(rest)
            length = int(auth["content-length"])
            assert 0 < length < 2**20
            body = json.loads(await reader.readexactly(length))
            stream = validate(provider, path, auth, body)
            self.calls.append((provider, path, body))
            status, kind = 200, "application/json"
            records = replies(provider, stream)
            if provider == "openai" and self.failure == "reject":
                status, data = 429, encode({"error": HIDDEN})
            elif stream:
                kind = "text/event-stream"
                if self.failure == "partial" and provider == "openai":
                    records = [
                        {"model": SERVED, "choices": [{"delta": {"content": OUTPUT}}]}
                    ]
                data = b"".join(
                    b"data: "
                    + (b"[DONE]" if record == "[DONE]" else encode(record))
                    + b"\n\n"
                    for record in records
                )
            else:
                data = encode(records[0])
            writer.write(
                f"HTTP/1.1 {status} Test\r\nContent-Type: {kind}\r\nContent-Length: {len(data)}\r\nConnection: close\r\n\r\n".encode()
                + data
            )
            await writer.drain()
        except (
            AssertionError,
            KeyError,
            IndexError,
            ValueError,
            TypeError,
            ConnectionError,
            asyncio.IncompleteReadError,
        ) as error:
            self.errors.append(error)
        finally:
            writer.close()


def target(provider):
    return {"tier": "cloud", "provider": provider, "model": MODELS[provider]}


async def run(role, service, keys, cloud, worker):
    _, url, db, redis = service
    cases = {}
    cloud.calls.clear()
    worker.payloads.clear()
    auth = headers(keys["admin"])

    async def route(provider, fallback=None, allow=True):
        await patch_policy(
            db,
            "normal",
            cloud_fallback={"enabled": True, "allow_text": allow},
            task_overrides={
                task: {"primary": target(provider), "fallback": fallback}
                for task in ("chat_completions", "text_summarize")
            },
        )

    async def summarize(name, providers, status=200, article=ARTICLE):
        before = len(cloud.calls)
        response = await client.post(
            TEXT,
            json={
                "tenant_id": "normal",
                "input": article,
                "locale": "tr",
                "options": {"max_tokens": 137, "private": PRIVATE},
            },
        )
        assert not cloud.errors, cloud.errors
        assert HIDDEN not in response.text and "fixture-" not in response.text
        doc = response.json()
        assert response.status_code == status, (role, name, doc)
        assert [p[0] for p in cloud.calls[before:]] == providers, (role, name, doc)
        if status == 200:
            for attempt in doc["routing"]["attempts"]:
                attempt.pop("latency_ms", None)
        else:
            assert doc["detail"]["error"]["code"] == "INFERENCE_FAILED"
        cases[name] = doc
        return doc

    async def chat(name, stream, providers, partial=False):
        before = len(cloud.calls)
        async with client.stream("POST", PATH, json=request(name, stream)) as response:
            assert not cloud.errors, cloud.errors
            assert response.status_code == 200, (role, name, response.status_code)
            if stream:
                _, doc = await response_events(response)
                if partial:
                    assert "error" in doc[-1] and OUTPUT in str(doc)
                else:
                    assert doc[-1] == "done"
                    assert doc[-2]["usage"] == USAGE, (role, name, doc)
                    assert (
                        "".join(
                            item["choices"][0]["delta"].get("content", "")
                            for item in doc[:-1]
                        )
                        == OUTPUT
                    )
            else:
                doc = normalize(json.loads(await response.aread()))
                assert (
                    doc["usage"] == USAGE
                    and doc["choices"][0]["message"]["content"] == OUTPUT
                )
            assert HIDDEN not in str(doc) and "fixture-" not in str(doc)
            assert [p[0] for p in cloud.calls[before:]] == providers
            cases[name] = doc

    async with httpx.AsyncClient(
        base_url=url, trust_env=False, headers=headers(keys["normal"])
    ) as client:
        catalog = await client.get("/v1/admin/providers", headers=auth)
        assert "fixture-" not in catalog.text
        configured = {
            row["id"]
            for row in catalog.json()["providers"]
            if row["key_status"] == "configured"
        }
        assert configured == set(CLOUD_PROVIDERS) == set(MODELS), configured
        for index, provider in enumerate(CLOUD_PROVIDERS, 1):
            await route(provider)
            preview = await client.get(
                "/v1/admin/routing/effective",
                headers=auth,
                params={"task": "text_summarize", "tenant_id": "normal"},
            )
            primary = preview.json()["primary"]
            assert (
                primary["key_status"] == "configured"
                and primary["provider"] == provider
            ), preview.json()
            cases[provider + "-preview"] = preview.json()
            if index == 1:
                async with db.transaction():
                    await db.execute("LOCK TABLE usage_daily IN SHARE MODE")
                    pending = asyncio.create_task(summarize(provider, [provider]))
                    await wait_for_meter(db)
                    assert not await cache_snapshot(redis), (
                        "uncommitted result in Redis"
                    )
                doc = await pending
            else:
                doc = await summarize(provider, [provider])
            assert (
                doc["source"] == "cloud"
                and doc["routing"]["model"] == provider + ":" + MODELS[provider]
            ), (role, provider, doc)
            assert doc["usage"]["total_tokens"] == 16 and OUTPUT in str(doc)
            cached = await summarize(provider + "-cache", [])
            assert (
                cached["usage"]["meter"] == "cache"
                and cached["usage"]["total_tokens"] == 0
            )
            await chat(provider + "-json", False, [provider])
            await chat(provider + "-sse", True, [provider])
            meter = await totals(db)
            assert meter == {"normal": (4 * index, 48 * index)}, (role, provider, meter)
        await route("openai", allow=False)
        await summarize("revoke", [], 502)
        await route("openai", target("anthropic"))
        cloud.failure = "reject"
        # A circuit belongs to one model, not to its provider.
        for other in ("openai", "openai:withdrawn-model"):
            await redis.set(
                f"provider_circuit:open_until:cloud:{other}", time.time() + 45, ex=45
            )
        await chat("failover", True, ["openai", "anthropic"])
        cloud.failure = "partial"
        meter = await totals(db)
        await chat("partial", True, ["openai"], partial=True)
        assert await totals(db) == meter
        cloud.failure = None
        await route("openai", {"tier": "local", "model": MODEL})
        await redis.set(
            f"provider_circuit:open_until:cloud:openai:{MODELS['openai']}",
            time.time() + 45,
            ex=45,
        )
        doc = await summarize("circuit", [], article="new")
        assert doc["source"] == "local" and len(worker.payloads) == 1
        assert doc["routing"]["attempts"][0]["reason"] == "circuit_open"
        assert await totals(db) == {"normal": (30, 352)}
    cases["calls"] = list(cloud.calls)
    cases["cache"] = await cache_snapshot(redis)
    return cases


async def main():
    worker, cloud = TextWorker(), Cloud()
    local = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
    remote = await asyncio.start_server(cloud.handle, "127.0.0.1", 0)
    async with (
        local,
        remote,
        gateways(
            local.sockets[0].getsockname()[1],
            cloud_port=remote.sockets[0].getsockname()[1],
        ) as (roles, keys, _),
    ):
        upgraded, fresh = [
            await run(role, roles[role], keys, cloud, worker) for role in ROLES
        ]
    assert not worker.errors and not cloud.errors
    assert upgraded.keys() == fresh.keys()
    for name, first in upgraded.items():
        if name == "calls":
            for a, b in zip(first, fresh[name], strict=True):
                assert a == b, (name, a, b)
        else:
            assert first == fresh[name], (name, first, fresh[name])
    print(
        f"cloud: {len(MODELS)} loopback providers, {len(fresh) - 2} matching scenarios per gateway, identical upstream requests, usage and cache"
    )


if __name__ == "__main__":
    asyncio.run(main())
