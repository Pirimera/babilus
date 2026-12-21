"""Compare the seven F4 administration endpoints and their private store effects."""

import asyncio
import json
import re

from tests.contract.client import ContractClient
from tests.integration.check_operations import ready, verify_private_stores
from tests.parity.environment import gateways

CONCURRENCY_KEY = "platform:job_consumer_concurrency"
FLAG = "platform:maintenance_mode"
MARKER = "test-path-that-must-not-be-logged"
ROUTES = [
    ("GET", "providers"),
    ("GET", "models"),
    ("POST", "models/not_registered/promote"),
    ("POST", "maintenance/enable"),
    ("POST", "maintenance/drain"),
    ("GET", "job-consumer"),
    ("PUT", "job-consumer"),
]


async def check_catalog(call, redis):
    providers = (await call("GET", "providers"))["providers"]
    assert [item["id"] for item in providers] == sorted(
        item["id"] for item in providers
    )
    assert {item["key_status"] for item in providers} == {"n/a", "missing"}
    by_id = {item["id"]: item for item in providers}
    assert by_id["openai"]["model_tasks"]["gpt-4.1-nano"] == ["text_summarize"]
    assert "moderation" in by_id["google"]["model_tasks"]["gemini-3.5-flash"]
    assert "_API_KEY" not in json.dumps(providers)
    models = (await call("GET", "models"))["models"]
    candidate = next(m for m in models if m["status"] == "registered" and m["type"])
    await call("POST", "models/not_registered/promote", 404, "MODEL_NOT_FOUND")
    promotion = f"models/{candidate['id']}/promote"
    await call(
        "POST", promotion, 409, "MODEL_PROMOTION_UNAVAILABLE", json={"path": MARKER}
    )
    assert (await call("GET", "models"))["models"] == models
    selection = f"models:production:{candidate['type']}"
    assert not await redis.exists(selection)
    await redis.set(selection, candidate["id"])
    candidate["status"] = "production"
    assert (await call("GET", "models"))["models"] == models


async def check_concurrency(call, redis):
    async def current(value, source="redis"):
        assert await call("GET", "job-consumer") == {
            "concurrency": value,
            "default_concurrency": 1,
            "min_concurrency": 1,
            "max_concurrency": 16,
            "source": source,
        }

    await current(1, "env")
    for invalid in (True, 1.5, "3", None):
        await call(
            "PUT", "job-consumer", 422, "INVALID_REQUEST", json={"concurrency": invalid}
        )
    for limit in (0, 17):
        await call(
            "PUT",
            "job-consumer",
            400,
            "INVALID_CONCURRENCY",
            json={"concurrency": limit},
        )
    assert not await redis.exists(CONCURRENCY_KEY)
    for raw, expected in ((" -2 ", 1), ("32", 16), ("bad", 1), (" 5 ", 5)):
        await redis.set(CONCURRENCY_KEY, raw)
        await current(expected)
    for limit in (1, 16):
        result = await call(
            "PUT",
            "job-consumer",
            json={"concurrency": limit},
            headers={"X-Forwarded-For": "192.0.2.1, 192.0.2.2"},
        )
        assert result["concurrency"] == limit
        assert await redis.get(CONCURRENCY_KEY) == str(limit).encode()
        await current(limit)


async def check_maintenance(call, client, db, redis):
    async def mode(enabled):
        assert await call(
            "POST",
            "maintenance/enable",
            json={"enabled": enabled},
            headers={"Tailscale-User-Login": "test@example.test"},
        ) == {"enabled": enabled}
        assert await redis.get(FLAG) == str(enabled).lower().encode()
        await ready(client, maintenance=enabled)

    async def drained(expected, suffix=""):
        assert await call("POST", "maintenance/drain" + suffix) == {
            "status": "drained",
            "queue_depth": 0,
            "maintenance_mode": expected,
        }
        await ready(client, maintenance=expected)

    for wrong in ("false", 1, None):
        await call(
            "POST",
            "maintenance/enable",
            422,
            "INVALID_REQUEST",
            json={"enabled": wrong},
        )
    await call(
        "POST", "maintenance/drain?leave_maintenance_on=maybe", 422, "INVALID_REQUEST"
    )
    await mode(True)
    await drained(True)
    await mode(False)
    await drained(True, "?leave_maintenance_on=yes")
    await mode(False)
    await db.execute("""
        INSERT INTO jobs (id,tenant_id,job_type,payload_json,status)
        VALUES ('j1','normal','test','{}','queued'),
               ('j2','normal','test','{}','processing'),
               ('j3','normal','test','{}','completed');
        INSERT INTO job_usage_events
        SELECT run_id,id,tenant_id,current_date,1,0,0 FROM jobs WHERE id='j3';
        INSERT INTO job_deliveries (delivery_id,run_id,job_id,callback_url,body)
        SELECT gen_random_uuid(),run_id,id,'https://callback.invalid','' FROM jobs WHERE id='j3';
    """)
    # Real 30-second timeout. Both gateway processes are exercised concurrently.
    assert await call("POST", "maintenance/drain") == {
        "status": "draining",
        "queue_depth": 3,
        "maintenance_mode": True,
    }
    await mode(False)
    # Verify readiness changes before completion and is restored after the last callback.
    async with asyncio.TaskGroup() as group:
        pending = group.create_task(drained(False))
        async with asyncio.timeout(5):
            while await redis.get(FLAG) != b"true":
                await asyncio.sleep(0.01)
        await ready(client, maintenance=True)
        await db.execute("UPDATE jobs SET status='completed' WHERE id IN ('j1','j2')")
        await asyncio.sleep(1.1)
        assert not pending.done()
        await db.execute(
            "UPDATE job_deliveries SET state='delivered' WHERE job_id='j3'"
        )


async def check(role, context, keys):
    _, url, db, redis = context
    await verify_private_stores(role, db, redis)
    observed = []
    async with ContractClient(base_url=url, trust_env=False, timeout=40) as client:

        async def call(method, path, status=200, code=None, **kwargs):
            response = await client.request(method, "/v1/admin/" + path, **kwargs)
            assert response.status_code == status, (
                role,
                method,
                path,
                response.status_code,
            )
            assert MARKER not in response.text
            assert all(key not in response.text for key in keys.values())
            payload = response.json()
            if code:
                assert payload["detail"]["error"]["code"] == code
            observed.append((method, path, payload))
            return payload

        for headers in ({}, {"Authorization": f"Bearer {keys['normal']}"}):
            for method, path in ROUTES:
                await call(method, path, 401, "UNAUTHORIZED", headers=headers)
        client.headers["Authorization"] = f"Bearer {keys['admin']}"
        await check_catalog(call, redis)
        await check_concurrency(call, redis)
        await check_maintenance(call, client, db, redis)
    rows = await db.fetch(
        "SELECT id,action,actor,tenant_id,details_json FROM audit_log ORDER BY created_at"
    )
    assert all(re.fullmatch(r"aud_[a-f0-9]{12}", row["id"]) for row in rows)
    effects = [
        (r["action"], r["actor"], r["tenant_id"], json.loads(r["details_json"]))
        for r in rows
    ]
    assert len(effects) == 11
    assert effects[0][0] == "model.promote_rejected"
    assert effects[1][1:3] == ("client:192.0.2.1", "__platform__")
    assert effects[3][1] == "test@example.test"
    assert effects[-3][0] == "maintenance.drain_timeout"
    assert effects[-1][0] == "maintenance.drain_complete"
    assert MARKER not in str(effects)
    assert all(token not in str(effects) for token in keys.values())
    return observed, effects


async def run():
    async with gateways(44555) as (roles, keys, _), asyncio.TaskGroup() as group:
        results = {
            role: group.create_task(check(role, context, keys))
            for role, context in roles.items()
        }
    upgraded, fresh = (results[role].result() for role in ("upgraded", "fresh"))
    for left, right in zip(upgraded[0], fresh[0], strict=True):
        assert left == right, left[:2]
    assert upgraded[1] == fresh[1]
    print(
        f"Platform parity passed for {len(upgraded[0])} requests, Redis state and {len(upgraded[1])} PostgreSQL audit entries"
    )


if __name__ == "__main__":
    asyncio.run(run())
