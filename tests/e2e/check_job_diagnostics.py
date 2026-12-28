"""B02. Follow synthetic jobs through the public API, signed delivery and private diagnostics."""

import asyncio
import json
from tempfile import TemporaryFile

import httpx

from tests.e2e.check_consumer import Pipeline
from tests.integration.check_operations import ready, scrape
from tests.parity.compare_jobs import STAGES
from tests.parity.consumer import consume
from tests.parity.environment import gateways

SUBMIT = "/v1/jobs/submit"
RECEIVER = "https://receiver.invalid/receive"


async def terminal(client, headers, job):
    async with asyncio.timeout(15):
        while True:
            response = await client.get(f"/v1/jobs/{job}", headers=headers)
            assert response.status_code == 200
            view = response.json()
            assert view["job_id"] == job
            state = view.get("callback_delivery", {}).get("state")
            assert state != "exhausted"
            if view["status"] in ("completed", "failed") and state == "delivered":
                return view
            await asyncio.sleep(0.05)


async def check(stage, service, client, keys, fixture, port, log):
    _, _, db, redis = service

    def auth(tenant):
        return {"Authorization": "Bearer " + keys[tenant]}

    body = {
        "tenant_id": "normal",
        "job_type": "content.enrich",
        "callback_url": RECEIVER,
        "callback_secret": fixture.secret,
        "input_urls": [],
        "options": {"input": "enrichment", "no_cache": True},
    }
    await ready(client)
    await db.execute(
        "INSERT INTO usage_daily(tenant_id,date,request_count) VALUES ('limited',current_date,1)"
    )
    for tenant, change, status in [
        ("normal", {"tenant_id": "limited"}, 403),
        ("normal", {"options": {}}, 400),
        ("limited", {"tenant_id": "limited"}, 429),
    ]:
        response = await client.post(SUBMIT, json=body | change, headers=auth(tenant))
        assert response.status_code == status, (stage, status, response.status_code)
        assert fixture.secret not in response.text and RECEIVER not in response.text
    assert not await db.fetchval("SELECT count(*) FROM jobs")
    assert not await redis.zcard("queue:jobs:v2:normal")

    async def submit(tenant, **options):
        response = await client.post(
            SUBMIT, json=body | {"tenant_id": tenant} | options, headers=auth(tenant)
        )
        assert response.status_code == 202
        return response.json()["job_id"]

    sample = await submit("normal", idempotency_key="sample")
    assert await submit("normal", idempotency_key="sample") == sample
    conflict = await client.post(
        SUBMIT,
        json=body | {"idempotency_key": "sample", "priority": "high"},
        headers=auth("normal"),
    )
    assert conflict.status_code == 409
    invalid = await submit("normal")
    revoked = await submit("fallback")
    # Simulate a malformed legacy payload and a policy change before claim.
    await db.execute(
        "UPDATE jobs SET payload_json=payload_json #- '{options,input}' WHERE id=$1 AND status='queued'",
        invalid,
    )
    await db.execute(
        """UPDATE tenant_policies SET policy_json=jsonb_set(policy_json,'{features,text}','false'),
           policy_version=policy_version+1 WHERE tenant_id='fallback'"""
    )
    metrics = await scrape(client, keys)
    for category in ("admission", "authorization", "input", "capacity"):
        assert (
            f'babilus_job_failures_total{{component="gateway",category="{category}",phase="submit"}} 1'
            in metrics
        ), (stage, category)
    assert all(s not in metrics for s in (fixture.secret, RECEIVER, invalid, revoked))
    assert (await client.get("/metrics", headers=auth("normal"))).status_code != 200
    manager = consume(service, keys, port, port, stderr=log)
    async with manager:
        success = await terminal(client, auth("normal"), sample)
        assert success["status"] == "completed" and success["error"] is None
        assert json.loads(fixture.deliveries[sample][-1])["status"] == "completed"
        assert (
            json.loads(success["result"]["enrichment"]["output"])["summary"] == "Haber"
        )
        for tenant, job, code in (
            ("normal", invalid, "JOB_INPUT_INVALID"),
            ("fallback", revoked, "JOB_ACCESS_DENIED"),
        ):
            view = await terminal(client, auth(tenant), job)
            assert view["status"] == "failed" and view["error"] == "Job rejected"
            signed = json.loads(fixture.deliveries[job][-1])
            assert signed["status"] == "failed" and signed["error"] == "Job rejected"
            assert view["error_code"] == signed["error_code"] == code
            for private in (
                "category",
                "job_failure",
                "authorization",
                fixture.secret,
                RECEIVER,
            ):
                assert private not in json.dumps([view, signed])
    log.seek(0)
    diagnostics = log.read().decode()
    assert fixture.secret not in diagnostics and RECEIVER not in diagnostics
    assert diagnostics.count("job_failure job=") == 2
    for job, category, code in (
        (invalid, "input", "JOB_INPUT_INVALID"),
        (revoked, "authorization", "JOB_ACCESS_DENIED"),
    ):
        assert (
            f"job_failure job={job} attempt=1 phase=failed category={category} error_code={code}"
            in diagnostics
        )
    assert fixture.calls == ["content_enrich"] and not fixture.errors
    assert set(fixture.deliveries) == {sample, invalid, revoked}
    # The first send gets a 503. Retry the signed body without rerunning inference.
    assert sum(map(len, fixture.deliveries.values())) == 4
    assert all(len(set(sent)) == 1 for sent in fixture.deliveries.values())
    assert await db.fetchval("SELECT count(*) FROM job_usage_events") == 3
    assert await db.fetchval("SELECT sum(request_count) FROM job_usage_events") == 1
    assert sorted(await redis.lrange("queue:jobs:dlq", 0, -1)) == sorted(
        [invalid.encode(), revoked.encode()]
    )
    print(
        f"{stage}: ready, sample completed and delivered, 2 distinct private rejection causes"
    )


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
