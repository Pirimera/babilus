"""Measure Rust jobs on fresh and upgraded schemas with isolated stores and signed callbacks."""

import argparse
import asyncio
import json
import os
import statistics
import sys

import httpx

from tests.e2e.check_consumer import Pipeline
from tests.parity.consumer import consume
from tests.parity.environment import ROLES, gateways

STAGES = ROLES
WARMUP = 5
PERIOD = 0.025
# Same clock and boundaries as deploy/diagnostics/job-latency.sql. Limit the
# population by ID so preparation and warmup never contribute to percentiles.
SAMPLES = """
SELECT j.id, d.body, j.attempts, d.attempts AS sends, u.request_count,
       extract(epoch FROM j.started_at - j.queued_at)::float8 * 1000 AS wait_ms,
       extract(epoch FROM j.completed_at - j.started_at)::float8 * 1000 AS work_ms,
       extract(epoch FROM d.finished_at - d.created_at)::float8 * 1000 AS delivery_ms
FROM jobs j JOIN job_deliveries d ON j.run_id = d.run_id AND d.job_id = j.id
JOIN job_usage_events u ON j.run_id = u.run_id AND u.job_id = j.id
WHERE j.id = ANY($1) AND j.status = 'completed' AND d.state = 'delivered'
  AND d.ciphertext IS NULL AND d.key_version IS NULL
  AND NOT EXISTS (SELECT FROM job_callback_secrets s WHERE s.job_id = j.id)
"""


async def batch(client, db, worker, label, count):
    worker.calls.clear()
    worker.deliveries.clear()
    loop = asyncio.get_running_loop()
    start = loop.time()
    offsets = []
    jobs = []
    for i in range(count):
        deadline = start + i * PERIOD
        await asyncio.sleep(max(0, deadline - loop.time()))
        offsets.append((loop.time() - deadline) * 1000)
        response = await client.post(
            "/v1/jobs/submit",
            json={
                "tenant_id": "normal",
                "job_type": "content.enrich",
                "callback_url": "https://receiver.invalid/receive",
                "callback_secret": worker.secret,
                "idempotency_key": f"{label}-{i}",
                "input_urls": [],
                "priority": "normal",
                "options": {
                    "input": "enrichment",
                    "no_cache": True,
                    "content_hash": f"{label}-{i}",
                },
            },
        )
        assert response.status_code == 202, response.status_code
        jobs.append(response.json()["job_id"])
    assert len(set(jobs)) == count
    async with asyncio.timeout(30):
        while True:
            progress = await db.fetchrow(
                """SELECT count(*) FILTER (WHERE d.state = 'delivered') AS delivered,
                          count(*) FILTER (WHERE j.status = 'failed' OR d.state = 'exhausted') AS failed
                   FROM jobs j LEFT JOIN job_deliveries d ON d.run_id=j.run_id
                   WHERE j.id = ANY($1)""",
                jobs,
            )
            assert not worker.errors and not progress["failed"], (
                worker.errors,
                dict(progress),
            )
            if progress["delivered"] == count:
                break
            await asyncio.sleep(0.05)
    rows = await db.fetch(SAMPLES, jobs)
    assert len(rows) == count and set(worker.deliveries) == set(jobs)
    assert worker.calls == ["content_enrich"] * count
    for row in rows:
        assert row["attempts"] == row["sends"] == row["request_count"] == 1
        assert worker.deliveries[row["id"]] == [row["body"]]
        body = json.loads(row["body"])
        assert body["status"] == "completed" and body["tenant_id"] == "normal"
        assert body["enrichment"]["content_hash"] == body["idempotency_key"]
        assert json.loads(body["enrichment"]["output"])["summary"] == "Haber"
    return rows, max(offsets)


async def trial(stage, samples):
    gateway = stage
    fixture = Pipeline()
    fixture.decline_first = False
    server = await asyncio.start_server(fixture.serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server, gateways(port) as (roles, keys, cpu):
        service = roles[gateway]
        _, url, db, _ = service
        manager = consume(service, keys, port, port)
        async with (
            manager as proc,
            httpx.AsyncClient(
                base_url=url,
                trust_env=False,
                headers={"Authorization": "Bearer " + keys["normal"]},
            ) as client,
        ):
            os.sched_setaffinity(
                proc.pid, {max(os.sched_getaffinity(0) - {cpu}, default=cpu)}
            )
            await batch(client, db, fixture, "warmup", WARMUP)
            rows, lag = await batch(client, db, fixture, "measure", samples)
            assert (
                await db.fetchval(
                    "SELECT sum(request_count) FROM usage_daily WHERE tenant_id='normal'"
                )
                == WARMUP + samples
            )
    metrics = {}
    for key in ("wait_ms", "work_ms", "delivery_ms"):
        values = [row[key] for row in rows]
        assert min(values) >= 0
        metrics[key] = round(
            statistics.quantiles(values, n=100, method="inclusive")[94], 3
        )
    return {"stage": stage, "max_launch_lag_ms": round(lag, 3), "p95": metrics}


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--full", action="store_true", help="Run three rotations at 40 jobs/s"
    )
    full = parser.parse_args().full
    count = 120 if full else 6
    runs = []
    for turn in range(3 if full else 1):
        for stage in STAGES[turn:] + STAGES[:turn]:
            result = await trial(stage, count)
            runs.append(result)
            print(f"Verified {stage} ({count} jobs)", file=sys.stderr, flush=True)
    print(
        json.dumps(
            {
                "synthetic": True,
                "samples_per_trial": count,
                "interval_ms": PERIOD * 1000,
                "runs": runs,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    asyncio.run(main())
