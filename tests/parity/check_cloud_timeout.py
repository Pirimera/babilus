"""Verify Rust upstream deadline accounting with isolated Redis and HTTP fixtures."""

import asyncio

import httpx

from tests.fixtures.fixture import Worker, encode
from tests.parity.check_cloud import MODELS, TEXT, target
from tests.parity.check_text import TextWorker, patch_policy
from tests.parity.compare import (
    PATH,
    headers,
    request,
    response_events,
    totals,
    validate_stream,
)
from tests.parity.environment import MODEL, gateways

FAILURES = f"provider_circuit:failures:cloud:openai:{MODELS['openai']}"
OPEN = f"provider_circuit:open_until:cloud:openai:{MODELS['openai']}"


class Stalled(Worker):
    def __init__(self):
        super().__init__()
        self.attempts = 0

    async def respond(self, reader, writer, first, payload, start):
        assert first == b"post /openai/chat/completions http/1.1"
        self.attempts += 1
        if payload.get("stream") and "after-first" in payload["messages"][0]["content"]:
            delta = encode({"choices": [{"delta": {"content": "visible"}}]})
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                b"Connection: close\r\n\r\ndata: " + delta + b"\n\n"
            )
            await writer.drain()
        self.started.set()
        assert not await asyncio.wait_for(reader.read(1), 4)
        self.released.set()
        return False


class Fallback(TextWorker):
    async def respond(self, reader, writer, first, payload, start):
        if payload["task"] == "chat_completions":
            return await Worker.respond(self, reader, writer, first, payload, start)
        return await super().respond(reader, writer, first, payload, start)


async def route(db, max_ms):
    await patch_policy(
        db,
        "normal",
        cloud_fallback={"enabled": True, "allow_text": True},
        task_overrides={
            name: {
                "primary": target("openai"),
                "fallback": {"tier": "local", "model": MODEL},
                "max_ms": max_ms,
            }
            for name in ("text_summarize", "chat_completions")
        },
    )


async def run(client, db, redis, cloud, local):
    await route(db, 3000)
    # Cancelling while waiting for headers or after a visible delta is not
    # evidence of a provider outage. Check that the actual upstream closes.
    for case in ("before-first", "after-first"):
        cloud.started.clear()
        cloud.released.clear()
        if case == "before-first":
            task = asyncio.create_task(client.post(PATH, json=request(case)))
            await asyncio.wait_for(cloud.started.wait(), 2)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        else:
            async with client.stream("POST", PATH, json=request(case)) as response:
                assert response.status_code == 200
                async for line in response.aiter_lines():
                    if "visible" in line:
                        break
                else:
                    raise AssertionError("Expected a visible delta")
        await asyncio.wait_for(cloud.released.wait(), 2)
        assert not await redis.exists(FAILURES, OPEN)
        assert not await totals(db)

    await route(db, 300)
    text = {"tenant_id": "normal", "input": "stall", "options": {"no_cache": True}}
    for count, (path, payload) in enumerate(
        [
            (TEXT, text),
            (PATH, request("buffered", False)),
            (PATH, request("before-first")),
            (PATH, request("after-first")),
            (TEXT, text),
        ],
        1,
    ):
        cloud.released.clear()
        async with client.stream("POST", path, json=payload) as response:
            if payload == request("after-first"):
                assert response.status_code == 200
                first, events = await response_events(response)
                assert first and events[-1]["error"]["code"] == "INFERENCE_FAILED"
                assert "done" not in events
            else:
                assert response.status_code == 502
                await response.aread()
                assert response.json()["detail"]["error"]["code"] == "INFERENCE_FAILED"
        await asyncio.wait_for(cloud.released.wait(), 2)
        assert await redis.get(FAILURES) == str(count).encode()
        assert await redis.exists(OPEN) == int(count == 5)
        assert not await totals(db)
        assert not local.payloads and not local.calls

    summary = await client.post(TEXT, json=text)
    assert summary.status_code == 200
    assert summary.json()["routing"]["attempts"][0]["reason"] == "circuit_open"
    assert summary.json()["source"] == "local" and len(local.payloads) == 1
    async with client.stream("POST", PATH, json=request("recovered")) as response:
        assert response.status_code == 200
        _, events = await response_events(response)
        validate_stream(events)
    assert cloud.attempts == 7 and (await redis.exists(OPEN))
    assert await totals(db) == {"normal": (2, 0)}


async def main():
    local, cloud = Fallback(), Stalled()
    async with (
        await asyncio.start_server(local.handle, "127.0.0.1", 0) as worker,
        await asyncio.start_server(cloud.handle, "127.0.0.1", 0) as remote,
        gateways(
            worker.sockets[0].getsockname()[1],
            cloud_port=remote.sockets[0].getsockname()[1],
        ) as (roles, keys, _),
    ):
        _, url, db, redis = roles["fresh"]
        async with httpx.AsyncClient(
            base_url=url, headers=headers(keys["normal"]), trust_env=False
        ) as client:
            await run(client, db, redis, cloud, local)
    assert not local.errors and not cloud.errors
    print("Rust cloud circuit passed disconnects, deadlines and local fallback")


if __name__ == "__main__":
    asyncio.run(main())
