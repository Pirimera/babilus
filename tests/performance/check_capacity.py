"""Exercise live capacity changes and job deadlines on private pilot stores."""

import asyncio
from collections import Counter, defaultdict

import httpx

from tests.e2e.check_consumer import Pipeline, wait_state
from tests.fixtures.fixture import USAGE, Worker, encode
from tests.integration.check_operations import verify_private_stores
from tests.integration.check_platform import CONCURRENCY_KEY
from tests.parity.check_text import patch_policy
from tests.parity.compare import headers, totals
from tests.parity.consumer import consume
from tests.parity.environment import gateways


class Gated(Worker):
    def __init__(self):
        super().__init__()
        self.entered = defaultdict(asyncio.Event)
        self.release = defaultdict(asyncio.Event)
        self.count = Counter()

    async def respond(self, reader, writer, first, payload, start):
        assert first == b"post /infer http/1.1" and payload["task"] == "content_enrich"
        case = payload["input"]
        self.count[case] += 1
        self.entered[case].set()
        if case.endswith("-deadline"):
            assert 0 < payload["timeout_seconds"] <= 0.5
            assert not await asyncio.wait_for(reader.read(1), 3)
            self.release[case].set()
            return False
        if not case.endswith("-third"):
            await asyncio.wait_for(self.release[case].wait(), 30)
        data = encode(
            {
                "status": "completed",
                "output": '{"primary_topic":"Gündem","summary":"Haber","urgency_score":1,"sentiment":"mixed"}',
                "usage": USAGE,
            }
        )
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
            b"Content-Length: %d\r\n\r\n" % len(data) + data
        )
        await writer.drain()
        return True


async def refreshed(redis):
    # Only the consumer reads this setting after the admin PUT returns.
    async with asyncio.timeout(8), redis.monitor() as monitor:
        while (await monitor.next_command())["command"] != f"GET {CONCURRENCY_KEY}":
            pass


async def renewed(db, job):
    query = "SELECT lease_expires_at FROM jobs WHERE id=$1 AND status='processing'"
    expires = await db.fetchval(query, job)
    assert expires
    async with asyncio.timeout(5):
        while await db.fetchval(query, job) == expires:
            await asyncio.sleep(0.04)
    assert await db.fetchval(query, job) > expires


async def run(role, service, keys, port, worker, target, receiver):
    _, url, db, redis = service
    await verify_private_stores(role, db, redis)
    for tenant, ms in (("normal", 45000), ("deadline", 500)):
        await patch_policy(
            db, tenant, task_overrides={"content_enrich": {"max_ms": ms}}
        )

    async with httpx.AsyncClient(base_url=url, trust_env=False) as client:

        async def limit(value):
            r = await client.put(
                "/v1/admin/job-consumer",
                headers=headers(keys["admin"]),
                json={"concurrency": value},
            )
            assert r.status_code == 200 and r.json()["concurrency"] == value

        async def submit(case, tenant="normal"):
            r = await client.post(
                "/v1/jobs/submit",
                headers=headers(keys[tenant]),
                json={
                    "tenant_id": tenant,
                    "job_type": "content.enrich",
                    "callback_url": "https://receiver.invalid/receive",
                    "callback_secret": receiver.secret,
                    "input_urls": [],
                    "options": {"input": role + "-" + case, "no_cache": True},
                },
            )
            assert r.status_code == 202, (role, case, r.status_code)
            return r.json()["job_id"]

        async def queued(job):
            row = await db.fetchrow("SELECT status,attempts FROM jobs WHERE id=$1", job)
            assert tuple(row) == ("queued", 0), (role, tuple(row))

        first, second = role + "-first", role + "-second"
        await limit(1)
        a = await submit("first")
        b = await submit("second")
        async with consume(service, keys, port, target, attempts=1):
            try:
                await asyncio.wait_for(worker.entered[first].wait(), 6)
                await renewed(db, a)
                await queued(b)
                await limit(2)
                await asyncio.wait_for(worker.entered[second].wait(), 8)
                await limit(1)
                worker.release[second].set()
                assert (await wait_state(db, b))["status"] == "completed"
                # A BZPOPMIN issued at limit 2 may still be waiting at refresh.
                await refreshed(redis)
                c = await submit("third")
                await renewed(db, a)
                await queued(c)
                assert await redis.zscore("queue:jobs:v2:normal", c) is not None
                cancelled = await submit("cancel")
                r = await client.delete(
                    f"/v1/jobs/{cancelled}", headers=headers(keys["normal"])
                )
                assert r.status_code == 204
            finally:
                worker.release[first].set()
                worker.release[second].set()
            for job in (a, c):
                assert (await wait_state(db, job))["status"] == "completed"
            timed = await submit("deadline", "deadline")
            await asyncio.wait_for(worker.release[role + "-deadline"].wait(), 5)
            row = await wait_state(db, timed)
            assert row["status"] == "failed" and row["attempts"] == 1

        assert not worker.errors and not receiver.errors
        assert not receiver.deliveries.get(cancelled)
        assert all(len(receiver.deliveries[j]) == 1 for j in (a, b, c, timed))
        assert (
            await db.fetchval("SELECT status FROM jobs WHERE id=$1", cancelled)
            == "cancelled"
        )
        usage = await db.fetch("SELECT job_id,request_count FROM job_usage_events")
        assert len(usage) == 4 and dict(usage) == {a: 1, b: 1, c: 1, timed: 0}
        assert await totals(db) == {"normal": (3, 0)}
        print(
            f"{role} → Rust: live 1→2→1, queued cancellation, deadline and accounting OK"
        )


async def main():
    if not __debug__:
        raise RuntimeError("Capacity checks require Python assertions")
    worker, receiver = Gated(), Pipeline()
    receiver.decline_first = False
    server = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
    callbacks = await asyncio.start_server(receiver.serve, "127.0.0.1", 0)
    port, target = (s.sockets[0].getsockname()[1] for s in (server, callbacks))
    async with server, callbacks, gateways(port) as (roles, keys, _):
        async with asyncio.TaskGroup() as group:
            for role, service in roles.items():
                group.create_task(
                    run(role, service, keys, port, worker, target, receiver)
                )
        assert worker.count == Counter(
            f"{role}-{case}"
            for role in roles
            for case in ("first", "second", "third", "deadline")
        )


if __name__ == "__main__":
    asyncio.run(main())
