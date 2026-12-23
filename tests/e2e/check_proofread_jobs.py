"""Queue a model-backed pack through both database setups and a signed receiver."""

import asyncio
import hashlib
import json
from tempfile import TemporaryFile

import httpx

from tests.e2e.check_consumer import Pipeline
from tests.e2e.check_job_diagnostics import RECEIVER, SUBMIT, terminal
from tests.parity.check_proofread import (
    CASES,
    GRANT,
    NAME,
    ProofreadWorker,
    policy_patch,
    reply,
)
from tests.parity.check_text import patch_policy
from tests.parity.compare_jobs import STAGES
from tests.parity.consumer import consume
from tests.parity.environment import gateways

TARGET = "capability.callback." + hashlib.sha256(RECEIVER.encode()).hexdigest()
QUOTE = "capability.evidence.quote@1.0.0"
QUEUE = "queue:jobs:v2:normal"


async def check(service, client, keys, worker, receiver, ports, log):
    _, _, db, redis = service
    headers = {"Authorization": "Bearer " + keys["normal"]}
    run = {"version": "0.1.0", "locale": "tr", "input": CASES[0]["input"]}
    body = {
        "tenant_id": "normal",
        "job_type": "capability.run",
        "callback_url": RECEIVER,
        "callback_secret": receiver.secret,
        "input_urls": [],
        "options": {"capability_id": NAME, "run": run},
    }

    async def policy(tenant="normal", grant=True, target=True, **features):
        await patch_policy(
            db,
            tenant,
            **policy_patch(grant=grant, features={TARGET: target, **features}),
        )

    async def submit(status, *, tenant="normal", options=None, **changes):
        response = await client.post(
            SUBMIT,
            json={
                **body,
                "tenant_id": tenant,
                "options": {**body["options"], **(options or {})},
                **changes,
            },
            headers={"Authorization": "Bearer " + keys[tenant]},
        )
        assert response.status_code == status, (response.status_code, response.text)
        return response.json().get("job_id")

    async def settled(job, attempts):
        async with asyncio.timeout(20):
            while not await db.fetchval(
                "SELECT EXISTS(SELECT FROM job_deliveries WHERE job_id=$1 AND attempts>=$2)",
                job,
                attempts,
            ):
                await asyncio.sleep(0.025)

    async def usage():
        return await db.fetchval(
            "SELECT coalesce(sum(request_count),0) FROM job_usage_events"
        )

    await submit(403)
    # The grants of another capability do not cover this one.
    await policy(grant=False, **{QUOTE: True})
    await submit(403)
    await policy(target=False)
    await submit(403)
    await policy(**{"capability.publishing.brief@0.1.0": True})
    for options in (
        {"run": {**run, "version": "0.1.1"}},
        {"run": {**run, "tenant_id": "normal"}},
        {"run": {**run, "sources": [{"ref": "a@1", "text": "a"}]}},
        {
            "capability_id": "publishing.brief",
            "run": {**run, "input": {}, "sources": [{"ref": "a@1", "text": "a"}]},
        },
    ):
        await submit(400, options=options)
    assert not await db.fetchval("SELECT count(*) FROM jobs")
    assert not worker.payloads

    worker.raw = json.dumps(reply(CASES[0]["expected"]), ensure_ascii=False)
    job = await submit(202, idempotency_key="proof")
    assert await submit(202, idempotency_key="proof") == job
    edited = {**run, "input": CASES[1]["input"]}
    await submit(409, idempotency_key="proof", options={"run": edited})
    assert await db.fetchval("SELECT count(*) FROM jobs") == 1
    # A grant removed after admission stops the job before inference and callback.
    await policy("fallback")
    revoked = await submit(202, tenant="fallback")
    await policy("fallback", grant=False)

    async with consume(
        service, keys, *ports, attempts=2, cloud_port=ports[0], stderr=log
    ):
        await settled(job, 1)
        assert len(receiver.deliveries[job]) == 1
        for changes in ({"grant": False}, {"text_generate": False}):
            sends = await db.fetchval(
                "SELECT attempts FROM job_deliveries WHERE job_id=$1", job
            )
            await policy(**changes)
            await settled(job, sends + 1)
            assert len(receiver.deliveries[job]) == 1
        await policy()
        view = await terminal(client, headers, job)
        await settled(revoked, 1)
        assert (
            await db.fetchval("SELECT status FROM jobs WHERE id=$1", revoked)
            == "failed"
        )
        assert revoked not in receiver.deliveries and len(worker.payloads) == 1

        result = view["result"]["capability"]
        assert result["output"] == CASES[0]["expected"]
        assert result["decision"]["code"] == "FINDINGS_REPORTED"
        first, second = receiver.deliveries[job]
        assert first == second and json.loads(first)["capability"] == result
        assert json.loads(first)["run_id"] == result["run_id"]
        # A stale queue notification for a finished job has no effect.
        await redis.zadd(QUEUE, {job: 1})
        assert await submit(202, idempotency_key="proof") == job

        worker.raw = '{"findings":[]}'
        clean = await submit(202, options={"run": edited})
        view = await terminal(client, headers, clean)
        assert view["status"] == "completed" and view["error"] is None
        assert view["result"]["capability"]["output"] == CASES[1]["expected"]
        assert len(worker.payloads) == 2 and await usage() == 2
        assert not await redis.zscore(QUEUE, job)

        # An unusable reply fails once. An unavailable engine is retried within the limit.
        worker.raw = '{"findings":[],"document":"Zirve 12 Mayıs"}'
        for mode, error, calls in (
            ("ok", "SCHEMA_VALIDATION_FAILED", 1),
            ("fail", "INFERENCE_FAILED", 2),
        ):
            before = len(worker.payloads)
            worker.mode = mode
            failed = await submit(202)
            view = await terminal(client, headers, failed)
            assert view["status"] == "failed" and view["error"] == error, view
            assert "capability" not in view["result"]
            assert "capability" not in json.loads(receiver.deliveries[failed][0])
            assert len(worker.payloads) == before + calls
            assert await usage() == 2
        worker.mode = "ok"

    # The stored function would record this decision under evidence.quote.
    await policy(**{QUOTE: True, "capability.outcomes": True})
    response = await client.post(
        f"/v1/runs/{result['run_id']}/outcomes",
        headers=headers,
        json={
            "event_id": "7f0c2a53-3c0b-4a43-9d0e-6b3f1f1f8a11",
            "decision": "accepted",
        },
    )
    assert response.status_code == 404
    assert not await db.fetchval("SELECT count(*) FROM run_outcomes")
    assert not worker.errors and not receiver.errors and not receiver.calls


async def stage_check(stage):
    worker, receiver = ProofreadWorker(), Pipeline()
    model = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
    sink = await asyncio.start_server(receiver.serve, "127.0.0.1", 0)
    ports = [server.sockets[0].getsockname()[1] for server in (model, sink)]
    async with model, sink, gateways(ports[0], cloud_port=ports[0]) as (roles, keys, _):
        service = roles[stage]
        with TemporaryFile() as log:
            async with httpx.AsyncClient(
                base_url=service[1], trust_env=False
            ) as client:
                await check(service, client, keys, worker, receiver, ports, log)
    print(stage, "queued proofreading, revocation, redelivery and failures passed")


async def main():
    for stage in STAGES:
        await stage_check(stage)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    asyncio.run(main())
