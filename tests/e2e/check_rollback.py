"""Consume a Rust admission on an upgraded store, restart, and retry its signed outbox."""

from __future__ import annotations

import asyncio
import json

import httpx

from tests.e2e.check_consumer import Pipeline, wait_state
from tests.parity.consumer import consume

CALLBACK = "https://receiver.invalid/receive"
LANE = "queue:jobs:v2:high"
TENANT = "normal"


async def main():
    from tests.parity.environment import gateways

    fixture = Pipeline()
    server = await asyncio.start_server(fixture.serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server, gateways(port) as (roles, keys, _):
        service = roles["upgraded"]
        _, url, db, redis = service
        secret = fixture.secret
        body = {
            "tenant_id": TENANT,
            "job_type": "content.enrich",
            "priority": "high",
            "callback_url": CALLBACK,
            "callback_secret": secret,
            "input_urls": [],
            "options": {
                "input": "enrichment",
                "locale": "tr",
                "content_hash": "fixture-hash",
            },
            "processing": {"type": "rollback", "title": "Deneme وثيقة"},
            "idempotency_key": "rollback-01",
        }
        async with httpx.AsyncClient(
            base_url=url,
            headers={"Authorization": "Bearer " + keys[TENANT]},
            trust_env=False,
        ) as client:
            admission = await client.post("/v1/jobs/submit", json=body)
            assert admission.status_code == 202
            job = admission.json()["job_id"]
            before = await db.fetchrow(
                "SELECT run_id,admission_seq FROM jobs WHERE id=$1", job
            )
            assert await redis.zscore(LANE, job) == before["admission_seq"]
            assert not await db.fetchval("SELECT count(*) FROM usage_daily")
            async with consume(service, keys, port, port):
                async with asyncio.timeout(10):
                    while not await db.fetchval(
                        "SELECT EXISTS(SELECT FROM job_deliveries WHERE job_id=$1 AND state='pending' AND attempts=1)",
                        job,
                    ):
                        await asyncio.sleep(0.02)
            assert await redis.zscore(LANE, job) is None
            first = await db.fetchrow(
                "SELECT * FROM job_deliveries WHERE job_id=$1", job
            )
            assert first["run_id"] == before["run_id"]
            assert (
                first["attempts"] == 1
                and first["state"] == "pending"
                and first["ciphertext"]
            )
            event = json.loads(first["body"])
            assert event["job_id"] == job and event["tenant_id"] == TENANT
            assert event["run_id"] == str(before["run_id"]) and event[
                "delivery_id"
            ] == str(first["delivery_id"])
            assert (
                event["status"] == "completed" and event["job_type"] == "content.enrich"
            )
            assert (
                event["processing"] == body["processing"]
                and event["idempotency_key"] == body["idempotency_key"]
            )
            assert event["enrichment"]["content_hash"] == "fixture-hash"
            assert json.loads(event["enrichment"]["output"])["summary"] == "Haber"
            assert len(fixture.calls) == 1 and fixture.calls[0] == "content_enrich"
            assert (
                await db.fetchval(
                    "SELECT request_count FROM usage_daily WHERE tenant_id=$1", TENANT
                )
                == 1
            )
            async with consume(service, keys, port, port):
                await wait_state(db, job)
            assert fixture.deliveries[job] == [first["body"], first["body"]]
            delivered = await db.fetchrow(
                "SELECT * FROM job_deliveries WHERE job_id=$1", job
            )
            assert (
                delivered["body"] == first["body"]
                and delivered["delivery_id"] == first["delivery_id"]
            )
            assert delivered["state"] == "delivered" and delivered["attempts"] == 2
            assert delivered["ciphertext"] is None and delivered["key_version"] is None
            assert not await db.fetchval("SELECT count(*) FROM job_callback_secrets")
            assert await db.fetchval("SELECT count(*) FROM job_deliveries") == 1
            usage = await db.fetch(
                "SELECT job_id,run_id,tenant_id,request_count,cloud_tokens FROM job_usage_events"
            )
            assert [tuple(r) for r in usage] == [(job, before["run_id"], TENANT, 1, 0)]
            assert await db.fetchval("SELECT sum(request_count) FROM usage_daily") == 1
            assert len(fixture.calls) == 1 and not fixture.errors
            view = await client.get(f"/v1/jobs/{job}")
            assert (
                view.status_code == 200
                and secret not in view.text
                and CALLBACK not in view.text
            )
            state = view.json()
            assert (
                state["status"] == "completed"
                and state["result"]["enrichment"] == event["enrichment"]
            )
            assert state["callback_delivery"] == {
                "delivery_id": str(first["delivery_id"]),
                "state": "delivered",
                "callback_delivered": True,
                "callback_attempts": 2,
            }
    print(
        "rollback: one Rust admission, one inference and charge, two verified callback attempts across restart"
    )


if __name__ == "__main__":
    asyncio.run(main())
