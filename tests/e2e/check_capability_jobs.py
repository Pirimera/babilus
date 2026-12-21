"""Pinned quote jobs across all supported gateway / consumer combinations."""

import asyncio
import hashlib
import json
from tempfile import TemporaryFile

import httpx

from tests.e2e.check_consumer import Pipeline
from tests.e2e.check_job_diagnostics import RECEIVER, SUBMIT, terminal
from tests.parity.check_text import patch_policy
from tests.parity.compare_jobs import STAGES
from tests.parity.consumer import consume
from tests.parity.environment import gateways

GRANT = "capability.evidence.quote@1.0.0"
TARGET = "capability.callback." + hashlib.sha256(RECEIVER.encode()).hexdigest()


async def check(stage, service, client, keys, fixture, port, log):
    _, _, db, redis = service
    headers = {"Authorization": "Bearer " + keys["normal"]}
    body = {
        "tenant_id": "normal",
        "job_type": "capability.run",
        "callback_url": RECEIVER,
        "callback_secret": fixture.secret,
        "input_urls": [],
        "idempotency_key": "quote",
        "options": {
            "capability_id": "evidence.quote",
            "run": {
                "version": "1.0.0",
                "locale": "en",
                "sources": [{"ref": "notice@2", "text": "In May"}],
                "input": {"quote": "May"},
            },
        },
    }

    async def submit(status, **changes):
        response = await client.post(SUBMIT, json=body | changes, headers=headers)
        assert response.status_code == status, (
            stage,
            response.status_code,
            response.text,
        )
        return response.json().get("job_id")

    await submit(403)
    await patch_policy(db, "normal", features={GRANT: True, TARGET: True})
    await submit(403, callback_url=RECEIVER + "?changed")
    options = body["options"]
    await submit(400, options=options | {"run": options["run"] | {"version": "2.0.0"}})
    assert not await db.fetchval("SELECT count(*) FROM jobs")
    assert not await redis.zcard("queue:jobs:v2:normal")
    job = await submit(202)
    assert await submit(202) == job
    await submit(
        409, options=options | {"run": options["run"] | {"input": {"quote": "June"}}}
    )
    assert await db.fetchval("SELECT count(*) FROM jobs") == 1
    assert await redis.zcard("queue:jobs:v2:normal") == 1
    await patch_policy(db, "fallback", features={GRANT: True, TARGET: True})
    revoked = await client.post(
        SUBMIT,
        json=body | {"tenant_id": "fallback"},
        headers={"Authorization": "Bearer " + keys["fallback"]},
    )
    assert revoked.status_code == 202
    blocked = revoked.json()["job_id"]
    await patch_policy(db, "fallback", features={GRANT: False, TARGET: True})
    # Lose the Redis index before startup. Both jobs must be recovered from PostgreSQL.
    await redis.delete("queue:jobs:v2:normal")

    async def attempted(job_id, count):
        async with asyncio.timeout(15):
            while not await db.fetchval(
                "SELECT EXISTS(SELECT FROM job_deliveries WHERE job_id=$1 AND attempts >= $2)",
                job_id,
                count,
            ):
                await asyncio.sleep(0.025)

    manager = consume(service, keys, port, port, stderr=log)
    async with manager:
        await attempted(job, 1)
        assert len(fixture.deliveries[job]) == 1
        await patch_policy(db, "normal", features={GRANT: True, TARGET: False})
        await attempted(job, 2)
        assert len(fixture.deliveries[job]) == 1
        await patch_policy(db, "normal", features={GRANT: True, TARGET: True})
        await attempted(blocked, 1)
        assert (
            await db.fetchval("SELECT status FROM jobs WHERE id=$1", blocked)
            == "failed"
        )
        assert blocked not in fixture.deliveries
        view = await terminal(client, headers, job)
        result = view["result"]["capability"]
        signed = json.loads(fixture.deliveries[job][0])
        assert result == signed["capability"] and result["run_id"] == signed["run_id"]
        assert result["output"] == {"status": "matched", "source_refs": ["notice@2"]}
        assert result["version"] == "1.0.0" and result["review_status"] == "required"
        assert (
            len(fixture.deliveries[job]) == 2 and len(set(fixture.deliveries[job])) == 1
        )
    assert await db.fetchval("SELECT sum(request_count) FROM job_usage_events") == 1
    assert blocked not in fixture.deliveries
    assert (
        await db.fetchval("SELECT attempts FROM job_deliveries WHERE job_id=$1", job)
        == 3
    )
    await patch_policy(
        db, "normal", features={GRANT: True, TARGET: True, "capability.outcomes": True}
    )
    outcome_path = f"/v1/runs/{signed['run_id']}/outcomes"
    event = {"event_id": "6507e722-8033-478e-a76b-16575953f8d2", "decision": "accepted"}
    responses = await asyncio.gather(
        *(client.post(outcome_path, headers=headers, json=event) for _ in range(2))
    )
    assert sorted(r.json()["duplicate"] for r in responses) == [False, True]
    assert await db.fetchval("SELECT count(*) FROM run_outcomes") == 1
    assert not fixture.errors and not fixture.calls
    print(stage, "pinned job, replay, conflict and signed retry passed")


async def main():
    for stage in STAGES:
        fixture = Pipeline()
        server = await asyncio.start_server(fixture.serve, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with server, gateways(port) as (roles, keys, _):
            service = roles[stage]
            with TemporaryFile() as log:
                async with httpx.AsyncClient(
                    base_url=service[1], trust_env=False
                ) as client:
                    await check(stage, service, client, keys, fixture, port, log)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    asyncio.run(main())
