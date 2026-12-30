"""Vision requests of one gateway may share the GPU up to their configured limit."""

from __future__ import annotations

import asyncio
import json
from email.parser import BytesHeaderParser

import httpx
import yaml

from tests.e2e.check_consumer import Pipeline, wait_state
from tests.fixtures.fixture import encode
from tests.integration.check_gpu import HOLDER, KEY, LOCK, UNLOCK, replace
from tests.integration.check_operations import verify_private_stores
from tests.parity.check_vision import GOOD, PNG, VisionWorker
from tests.parity.compare import PATH, headers, request, totals
from tests.parity.consumer import consume
from tests.parity.environment import gateways


class SlowWorker(VisionWorker):
    def __init__(self):
        super().__init__()
        self.running = self.peak = 0

    async def infer(self, reader, payload):
        self.running += 1
        self.peak = max(self.peak, self.running)
        try:
            await asyncio.sleep(0.4)
            return await super().infer(reader, payload)
        finally:
            self.running -= 1


async def single_device(role, db, redis):
    root = (await verify_private_stores(role, db, redis)).parent / "config"
    devices = root / "devices/profiles.yaml"
    config = yaml.safe_load(devices.read_bytes())
    profile = config["profiles"]["dev-local"]
    profile["gpu"]["count"] = 1
    profile["gpu_mutex"] = {"mode": "single_heavy"}
    replace(devices, config)


async def verify(service, worker, keys, port, limit):
    _, url, db, redis = service
    await single_device("fresh", db, redis)
    body = {
        "image_url": f"http://127.0.0.1:{port}/media/image",
        "tasks": ["labels"],
        "tenant_id": "normal",
    }
    async with httpx.AsyncClient(
        base_url=url, headers=headers(keys["normal"]), trust_env=False, timeout=30
    ) as client:
        results = await asyncio.gather(
            *(client.post("/v1/vision/analyze", json=body) for _ in range(6))
        )
    assert [r.json()["status"] for r in results] == ["completed"] * 6
    assert len(worker.calls) == 6 and worker.peak == limit, (worker.peak, limit)
    # The last request gives back both locks.
    async with asyncio.timeout(4):
        while await redis.exists(KEY + "0") or await db.fetchval(HOLDER, 0):
            await asyncio.sleep(0.02)


class Batch:
    def __init__(self):
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.order = []
        self.downloads = 0

    async def handle(self, reader, writer):
        try:
            request = await reader.readuntil(b"\r\n\r\n")
            line, raw = request.split(b"\r\n", 1)
            headers = BytesHeaderParser().parsebytes(raw)
            assert "Authorization" not in headers
            if line.startswith(b"GET /media/image "):
                self.downloads += 1
                data = PNG
            else:
                assert line.startswith(b"POST /infer ")
                body = await reader.readexactly(int(headers["Content-Length"]))
                task = json.loads(body)["task"]
                if task == "labels":
                    self.order.append("vision")
                    self.started.set()
                    await asyncio.wait_for(self.release.wait(), 8)
                    data = encode({"status": "completed", "labels": GOOD["labels"]})
                else:
                    assert task == "chat_completions"
                    self.order.append("text")
                    data = encode({"status": "completed", "output": "Merhaba!"})
            writer.write(
                b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: %d\r\n\r\n"
                % len(data)
                + data
            )
            await writer.drain()
        finally:
            writer.close()


async def submit(client, receiver, port):
    response = await client.post(
        "/v1/jobs/submit",
        json={
            "tenant_id": "normal",
            "job_type": "recognize",
            "callback_url": "https://receiver.invalid/receive",
            "callback_secret": receiver.secret,
            "input_urls": [{"url": f"http://127.0.0.1:{port}/media/image"}],
            "options": {"tasks": ["labels"]},
        },
    )
    assert response.status_code == 202
    return response.json()["job_id"]


async def mixed(role, service, keys, port, worker, receiver, callback):
    _, url, db, redis = service
    await single_device(role, db, redis)
    order, live = "gpu_wait:0:order", "gpu_wait:0:live"
    worker.order.clear()
    worker.started.clear()
    worker.release.clear()

    async def pending(n):
        async with asyncio.timeout(3):
            while await redis.zcard(order) != n or await redis.zcard(live) != n:
                await asyncio.sleep(0.01)

    async with (
        httpx.AsyncClient(
            base_url=url, headers=headers(keys["normal"]), trust_env=False, timeout=12
        ) as client,
        consume(
            service,
            keys,
            port,
            callback,
            concurrency=3,
            settings={"VISION_CONCURRENCY": "3"},
        ),
    ):

        async def text(tenant):
            return await client.post(
                PATH, headers=headers(keys[tenant]), json=request("wait", False)
            )

        # A dead waiter's position must not block a live consumer.
        for key in (order, live):
            await redis.zadd(key, {"gone": 1})
        first = await submit(client, receiver, port)
        await asyncio.wait_for(worker.started.wait(), 5)
        await pending(0)
        assert (await text("denied")).status_code == 403
        assert (await text("deadline")).status_code == 502
        await pending(0)
        assert not await redis.exists(order, live)
        # An interactive request passes recent jobs but never one that has
        # already waited longer than the priority window. Use the store clock.
        seconds, micros = await redis.time()
        now = seconds * 1_000_000 + micros
        await redis.zadd(order, {"older": now - 16_000_000, "recent": now - 5_000_000})
        await redis.zadd(live, {"older": now, "recent": now})
        call = asyncio.create_task(text("normal"))
        try:
            await pending(3)
            ahead, ticket, behind = await redis.zrange(order, 0, -1)
            assert (ahead, behind) == (b"older", b"recent")
            for key in (order, live):
                await redis.zrem(key, "older", "recent")
            await pending(1)
            # The consumer still has spare batch capacity, but a different
            # process has requested the same physical device for text.
            second = await submit(client, receiver, port)
            await pending(2)
            assert await redis.zrank(order, ticket) == 0
            assert worker.order == ["vision"]
        finally:
            worker.release.set()
        assert (await call).status_code == 200
        for job in (first, second):
            row = await wait_state(db, job)
            assert (row["status"], row["attempts"], row["sends"]) == ("completed", 1, 1)
            assert receiver.deliveries[job] == [row["body"]]
        await pending(0)
        assert worker.order == ["vision", "text", "vision"]
        assert await totals(db) == {"normal": (3, 0)}
        assert await db.fetchval("SELECT count(*) FROM job_usage_events") == 2
        async with asyncio.timeout(3):
            while await redis.exists(order, live, KEY + "0") or await db.fetchval(
                HOLDER, 0
            ):
                await asyncio.sleep(0.01)


async def backpressure(service, keys, port, receiver, callback):
    _, url, db, redis = service
    async with (
        httpx.AsyncClient(
            base_url=url, headers=headers(keys["normal"]), trust_env=False
        ) as client,
        consume(service, keys, port, callback, concurrency=3, attempts=1),
    ):
        # With one GPU slot, two jobs can hold image bytes. The third must
        # wait for memory without starting a download. Hold a real fence past
        # both the old 30s GPU wait and the 60s media deadline.
        assert await db.fetchval(LOCK, 0)
        try:
            jobs = [await submit(client, receiver, port) for _ in range(3)]
            async with asyncio.timeout(8):
                while (
                    await redis.zcard("gpu_wait:0:order") != 2
                    or await db.fetchval(
                        "SELECT count(*) FROM jobs WHERE status='processing'"
                    )
                    != 3
                ):
                    await asyncio.sleep(0.05)
            await asyncio.sleep(61)
            assert await redis.zcard("gpu_wait:0:order") == 2
            assert (
                await db.fetchval("SELECT count(*) FROM jobs WHERE status='processing'")
                == 3
            )
            assert all(job not in receiver.deliveries for job in jobs)
        finally:
            assert await db.fetchval(UNLOCK, 0)
        for job in jobs:
            row = await wait_state(db, job)
            assert (row["status"], row["attempts"], row["sends"]) == ("completed", 1, 1)
            assert receiver.deliveries[job] == [row["body"]]
        assert await db.fetchval("SELECT count(*) FROM job_usage_events") == 3
        assert await totals(db) == {"normal": (3, 0)}
        async with asyncio.timeout(3):
            while await redis.exists(
                "gpu_wait:0:order", "gpu_wait:0:live", KEY + "0"
            ) or await db.fetchval(HOLDER, 0):
                await asyncio.sleep(0.02)


async def main():
    for limit, settings in ((1, {}), (3, {"VISION_CONCURRENCY": "3"})):
        worker = SlowWorker()
        server = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with (
            server,
            gateways(port, media=True, timeout_ms=30_000, settings=settings) as (
                roles,
                keys,
                _,
            ),
        ):
            await verify(roles["fresh"], worker, keys, port, limit)
        assert not worker.errors
        print(f"Vision lease carried {limit} concurrent request(s)")
    worker = Batch()

    receiver = Pipeline()
    receiver.decline_first = False
    server = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
    callbacks = await asyncio.start_server(receiver.serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    callback = callbacks.sockets[0].getsockname()[1]
    async with (
        server,
        callbacks,
        gateways(port, media=True, timeout_ms=30_000) as (roles, keys, _),
    ):
        for role, service in roles.items():
            await mixed(role, service, keys, port, worker, receiver, callback)
    assert not receiver.errors
    print("Interactive text precedes a new batch member in both installations")

    worker = Batch()
    worker.release.set()
    receiver = Pipeline()
    receiver.decline_first = False
    server = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
    callbacks = await asyncio.start_server(receiver.serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    callback = callbacks.sockets[0].getsockname()[1]
    async with server, callbacks, gateways(port, media=True) as (roles, keys, _):
        for role, (_, _, db, redis) in roles.items():
            await single_device(role, db, redis)
        await asyncio.gather(
            *(
                backpressure(service, keys, port, receiver, callback)
                for service in roles.values()
            )
        )
    assert worker.downloads == 6 and worker.order == ["vision"] * 6
    assert not receiver.errors
    print(
        "Queued jobs waited for memory and GPU without retrying in both installations"
    )


if __name__ == "__main__":
    asyncio.run(main())
