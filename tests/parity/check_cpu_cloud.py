"""Exercise cloud-only deployments with real stores, fixture providers and no workers."""

import asyncio

import httpx

from tests.parity.check_cloud import TEXT, Cloud, target
from tests.parity.check_text import cache_snapshot, patch_policy
from tests.parity.compare import totals
from tests.parity.environment import MODEL, gateways

TENANT = {"tenant_id": "normal"}
TEXT_BODY = {**TENANT, "input": "Example text", "options": {"max_tokens": 120}}
JOB = {
    **TENANT,
    "job_type": "content.enrich",
    "input_urls": [],
    "options": {"input": "Example job"},
    "callback_url": "https://receiver.invalid/receive",
    "callback_secret": "fixture-callback-key",
    "idempotency_key": "cpu-request",
}
SUBMIT = "/v1/jobs/submit"
CLOUD = {"enabled": True, "allow_text": True}
LOCAL = {"tier": "local", "model": MODEL}


async def exercise(service, keys, cloud):
    _, url, db, redis = service
    admin = {"Authorization": "Bearer " + keys["admin"]}
    cloud.calls.clear()
    cloud.failure = None
    async with httpx.AsyncClient(
        base_url=url,
        headers={"Authorization": "Bearer " + keys["normal"]},
        trust_env=False,
    ) as client:
        ready = (await client.get("/ready")).json()
        assert ready["ready"] and ready["device_profile"] == "vps-cpu"
        assert ready["gpu"] == {"available": False, "count": 0, "mock": False}
        detail = await client.get("/v1/admin/health/detail", headers=admin)
        assert detail.json()["workers"] == {}

        async def denied(path, payload, **kwargs):
            response = await client.post(path, json=payload, **kwargs)
            assert response.status_code == 503, (path, response.status_code)
            assert response.json()["detail"]["error"]["code"] == "TASK_UNAVAILABLE"

        await denied(TEXT, TEXT_BODY)
        await denied(SUBMIT, JOB)
        await denied(
            "/v1/chat/completions",
            {
                **TENANT,
                "messages": [{"role": "user", "content": "hello"}],
                "stream": True,
            },
        )
        await patch_policy(db, "normal", cloud_fallback=CLOUD)
        for path, payload in [
            ("/v1/text/embed", {"input": "test"}),
            ("/v1/audio/tts", {"text": "test"}),
            (
                "/v1/vision/analyze",
                {"image_url": "http://localhost/private", "tasks": ["labels"]},
            ),
        ]:
            await denied(path, {**TENANT, **payload})
        await denied(
            SUBMIT,
            {
                **JOB,
                "job_type": "transform",
                "input_urls": [{"url": "http://localhost/private"}],
            },
        )
        assert not await db.fetchval("SELECT count(*) FROM jobs")
        assert not await db.fetchval("SELECT count(*) FROM job_callback_secrets")
        assert not await redis.keys("queue:jobs:*")
        assert not await totals(db) and not cloud.calls

        # Device defaults must work even with no local model process.
        first = await client.post(TEXT, json=TEXT_BODY)
        assert first.status_code == 200 and first.json()["source"] == "cloud"
        assert [call[0] for call in cloud.calls] == ["anthropic"]
        overrides = {"text_summarize": {"primary": LOCAL, "fallback": target("openai")}}
        await patch_policy(db, "normal", task_overrides=overrides)
        preview = (
            await client.get(
                "/v1/admin/routing/effective",
                headers=admin,
                params={**TENANT, "task": "text_summarize"},
            )
        ).json()
        assert [entry["provider_id"] for entry in preview["provider_chain"]] == [
            "openai"
        ]
        second = await client.post(
            TEXT, json={**TEXT_BODY, "input": "Allowed fallback"}
        )
        assert second.status_code == 200 and second.json()["source"] == "cloud"
        cloud.failure = "reject"
        outage = await client.post(
            TEXT, json={**TEXT_BODY, "input": "Provider offline"}
        )
        assert outage.status_code == 502
        assert outage.json()["detail"]["error"]["code"] == "INFERENCE_FAILED"
        assert [call[0] for call in cloud.calls] == ["anthropic", "openai", "openai"]
        assert not cloud.errors
        cached = await cache_snapshot(redis)
        assert cached

        admission = await client.post(SUBMIT, json=JOB)
        assert admission.status_code == 202
        job = admission.json()["job_id"]
        assert (await client.post(SUBMIT, json=JOB)).json()["job_id"] == job
        assert await redis.zcard("queue:jobs:v2:normal") == 1
        await redis.zrem("queue:jobs:v2:normal", job)
        await patch_policy(
            db, "normal", cloud_fallback={"enabled": False}, task_overrides={}
        )
        await denied(TEXT, TEXT_BODY)
        await denied(f"/v1/jobs/{job}/ensure-enqueued", None)
        await db.execute("UPDATE jobs SET status='failed' WHERE id=$1", job)
        await denied(f"/v1/admin/jobs/{job}/requeue", {}, headers=admin)
        assert await db.fetchval("SELECT status FROM jobs WHERE id=$1", job) == "failed"
        assert not await redis.keys("queue:jobs:*")
        assert await cache_snapshot(redis) == cached and len(cloud.calls) == 3
        assert await totals(db) == {"normal": (2, 32)}
        return ready, preview, cloud.calls.copy()


async def main():
    cloud = Cloud()
    attempted = []

    async def unexpected(reader, writer):
        attempted.append(True)
        writer.close()

    async with (
        await asyncio.start_server(unexpected, "127.0.0.1", 0) as worker,
        await asyncio.start_server(cloud.handle, "127.0.0.1", 0) as provider,
        gateways(
            worker.sockets[0].getsockname()[1],
            cloud_port=provider.sockets[0].getsockname()[1],
            device_profile="vps-cpu",
        ) as (roles, keys, _),
    ):
        upgraded, fresh = [
            await exercise(service, keys, cloud) for service in roles.values()
        ]
        assert upgraded == fresh and not attempted
    print(
        "CPU gateways agree on readiness, cloud requests, admission, usage and queue effects"
    )


if __name__ == "__main__":
    asyncio.run(main())
