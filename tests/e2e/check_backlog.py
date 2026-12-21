"""Recover aged jobs from PostgreSQL and validate the latency snapshot on private stores."""

import asyncio
import json
import math
from datetime import timedelta

import httpx

from tests.e2e.check_consumer import Pipeline, wait_state
from tests.e2e.check_service import Receiver, latency
from tests.integration.check_operations import verify_private_stores
from tests.parity.compare import headers, totals
from tests.parity.consumer import consume
from tests.parity.environment import gateways

LANE = "queue:jobs:v2:normal"


def check_age(snapshot, field, since):
    elapsed = (snapshot["observed_at"] - since).total_seconds()
    assert math.isclose(float(snapshot[field]), elapsed, abs_tol=1e-6, rel_tol=0)


def check_p95(actual, durations):
    # percentile_cont interpolates between the two observations.
    low, high = sorted(duration.total_seconds() * 1000 for duration in durations)
    assert low >= 0
    assert math.isclose(actual, low + 0.95 * (high - low), abs_tol=1e-6, rel_tol=1e-12)


async def run(role, service, keys, port, worker):
    _, url, db, redis = service
    await verify_private_stores(role, db, redis)
    receiver = Receiver()
    receiver.decline_first = True
    worker.calls.clear()
    server = await asyncio.start_server(receiver.serve, "127.0.0.1", 0)
    target = server.sockets[0].getsockname()[1]
    async with (
        server,
        httpx.AsyncClient(
            base_url=url, headers=headers(keys["normal"]), trust_env=False
        ) as client,
    ):

        async def submit(key):
            response = await client.post(
                "/v1/jobs/submit",
                json={
                    "tenant_id": "normal",
                    "job_type": "content.enrich",
                    "callback_url": "https://receiver.invalid/receive",
                    "callback_secret": receiver.secret,
                    "priority": "normal",
                    "idempotency_key": key,
                    "input_urls": [],
                    "options": {"input": "enrichment", "no_cache": True},
                },
            )
            assert response.status_code == 202, (role, response.status_code)
            return response.json()["job_id"]

        queued = {}
        for hours in (49, 25):
            key = f"backlog-{hours}"
            job = await submit(key)
            since = await db.fetchval(
                """UPDATE jobs SET created_at=statement_timestamp()-$2::interval,
                          queued_at=statement_timestamp()-$2::interval
                   WHERE id=$1 AND status='queued' RETURNING queued_at""",
                job,
                timedelta(hours=hours),
            )
            assert since is not None
            queued[job] = (key, since)
        assert await redis.zrem(LANE, *queued) == 2
        assert await redis.zcard(LANE) == 0
        before = await latency(db)
        assert before["observed_at"] - before["window_start"] == timedelta(days=1)
        assert before["queued_jobs"] == 2 and before["pending_deliveries"] == 0
        assert before["completed_samples"] == before["delivered_samples"] == 0
        assert before["wait_p95_ms"] is before["work_p95_ms"] is None
        check_age(before, "oldest_queued_seconds", min(t for _, t in queued.values()))
        assert before["oldest_queued_seconds"] >= 49 * 3600
        assert not await totals(db)

        async with consume(service, keys, port, target, concurrency=1):
            # Hold the first signed callback open. A single inference slot must
            # still be able to finish the second job and persist both charges.
            try:
                async with asyncio.timeout(8):
                    await receiver.arrived.wait()
                    while await db.fetchval("SELECT count(*) FROM job_deliveries") < 2:
                        await asyncio.sleep(0.04)
                pending = await latency(db)
                assert (
                    pending["queued_jobs"] == 0 and pending["pending_deliveries"] == 2
                )
                assert pending["oldest_queued_seconds"] is None
                assert (
                    pending["completed_samples"] == 2
                    and pending["delivered_samples"] == 0
                )
                assert pending["delivery_p95_ms"] is None
                first = await db.fetchval("SELECT min(created_at) FROM job_deliveries")
                check_age(pending, "oldest_pending_delivery_seconds", first)
                assert await totals(db) == {"normal": (2, 0)}
            finally:
                receiver.release.set()

            sends = []
            for job, (key, _) in queued.items():
                row = await wait_state(db, job)
                assert row["status"] == "completed" and row["attempts"] == 1
                assert row["key_version"] is row["ciphertext"] is None
                sends.append(row["sends"])
                assert receiver.deliveries[job] == [row["body"]] * row["sends"]
                event = json.loads(row["body"])
                assert event["idempotency_key"] == key
                assert event["run_id"] == str(row["run_id"])
                assert event["delivery_id"] == str(row["delivery_id"])
                assert await submit(key) == job
            assert sorted(sends) == [1, 2]
            assert await redis.zcard(LANE) == 0

        assert worker.calls == ["content_enrich"] * 2
        assert not worker.errors and not receiver.errors
        assert await totals(db) == {"normal": (2, 0)}
        assert await db.fetchval("SELECT count(*) FROM job_usage_events") == 2
        assert not await db.fetchval("SELECT count(*) FROM job_callback_secrets")
        records = await db.fetch(
            """SELECT j.id, j.queued_at, j.started_at, j.completed_at,
                      d.created_at, d.finished_at
               FROM jobs j JOIN job_deliveries d ON j.run_id=d.run_id
               JOIN job_usage_events u ON u.run_id=j.run_id AND u.job_id=j.id
               WHERE u.tenant_id='normal' AND u.request_count=1 AND u.cloud_tokens=0"""
        )
        assert {r["id"]: r["queued_at"] for r in records} == {
            job: since for job, (_, since) in queued.items()
        }
        after = await latency(db)
        assert after["queued_jobs"] == after["pending_deliveries"] == 0
        assert (
            after["oldest_queued_seconds"]
            is after["oldest_pending_delivery_seconds"]
            is None
        )
        assert after["completed_samples"] == after["delivered_samples"] == 2
        check_p95(
            after["wait_p95_ms"], (r["started_at"] - r["queued_at"] for r in records)
        )
        check_p95(
            after["work_p95_ms"], (r["completed_at"] - r["started_at"] for r in records)
        )
        check_p95(
            after["delivery_p95_ms"],
            (r["finished_at"] - r["created_at"] for r in records),
        )
        print(
            f"{role} → Rust: 49h/25h backlog recovered, p95 and ages verified, 2 charges, 1 callback retry OK"
        )


async def main():
    if not __debug__:
        raise RuntimeError("Backlog checks require Python assertions")
    worker = Pipeline()
    server = await asyncio.start_server(worker.serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server, gateways(port) as (roles, keys, _):
        for role, service in roles.items():
            await run(role, service, keys, port, worker)


if __name__ == "__main__":
    asyncio.run(main())
