"""Check admin policy rotation, routing validation, versioned cache and daily counters."""

import asyncio
import hashlib
import json
import secrets

from tests.contract.client import ContractClient
from tests.integration.check_operations import verify_private_stores
from tests.parity.environment import MODEL, gateways

TENANTS = "/v1/admin/tenants"
POLICY = TENANTS + "/normal/policy"
OTHER = TENANTS + "/other/policy"
USAGE = "/v1/admin/usage"
CACHE = "policy:v2:normal"
PRIVATE = "private-value-must-not-leak"


def digest(value):
    return "sha256:" + hashlib.sha256(value.encode()).hexdigest()


def headers(value):
    return {"Authorization": f"Bearer {value}"}


async def check_usage(call, db):
    await db.execute("""
        INSERT INTO usage_daily(tenant_id,date,request_count,gpu_seconds,cloud_tokens)
        VALUES ('normal',current_date,2,1.25,17), ('other',current_date,1,1.0,23),
               ('normal',current_date-1,5,0.1,47)
    """)
    for params in ({}, {"tenant_id": ""}):
        await call("GET", USAGE, 422, "INVALID_REQUEST", params=params)
    today = await db.fetchval("SELECT current_date::text")
    for tenant, counts in (("normal", (2, 1.25, 17)), ("missing", (0, 0.0, 0))):
        for _ in range(2):
            assert await call("GET", USAGE, params={"tenant_id": tenant}) == {
                "tenant_id": tenant,
                "date": today,
                "request_count": counts[0],
                "gpu_seconds": counts[1],
                "cloud_tokens": counts[2],
            }
    assert await db.fetchval("SELECT count(*) FROM usage_daily") == 3


async def check_validation(call, db, redis, keys):
    await redis.set("policy:v2:other", '90210\n{"tenant_id":"other"}')
    assert await call("GET", OTHER) == {"tenant_id": "other", "status": "not_synced"}
    assert "other" not in [
        r["tenant_id"] for r in (await call("GET", TENANTS))["tenants"]
    ]
    own_hash = digest(keys["normal"])
    resp = await call(
        "PUT",
        OTHER,
        409,
        "POLICY_KEY_CONFLICT",
        json={"tenant_id": "other", "auth": {"api_key_hash": own_hash}},
    )
    assert own_hash not in str(resp)
    for change in (
        {"tenant_id": "different"},
        {"tenant_id": " "},
        {"enabled": None},
        {"quota": []},
        {"models": {"llm": 1}},
        {"models": {"llm": "missing"}},
        *(
            {"auth": {"api_key_hash": bad}}
            for bad in (1, "", PRIVATE, "sha256:" + "A" * 64)
        ),
        *(
            {"task_overrides": route}
            for route in (
                {"invalid": {}},
                {"text_rewrite": {"max_ms": True}},
                {"text_rewrite": {"max_ms": 0}},
                {"chat_completions": {"primary": None}},
                {
                    "text_generate": {
                        "fallback": {"tier": "local", "model": MODEL, "extra": PRIVATE}
                    }
                },
                {
                    "text_translate": {
                        "fallback": {
                            "tier": "local",
                            "model": MODEL,
                            "provider": "local_tts",
                        }
                    }
                },
                {"vision_analyze": {"primary": {"tier": "local", "model": MODEL}}},
                {
                    "text_rewrite": {
                        "primary": {
                            "tier": "cloud",
                            "provider": "openai",
                            "model": "gpt-4.1-nano",
                        }
                    }
                },
            )
        ),
    ):
        await call(
            "PUT",
            POLICY,
            422,
            "INVALID_REQUEST",
            json={"tenant_id": "normal", **change},
        )
    assert not await db.fetchval("SELECT EXISTS (SELECT FROM audit_log)")


async def check_rotation(call, db, redis, keys):
    old = await call("GET", POLICY)
    assert old["auth"]["api_key_hash"] == digest(keys["normal"])
    old_cache = await redis.get(CACHE)
    assert old_cache and old_cache.startswith(b"1\n")
    policy = {
        "tenant_id": "normal",
        "display_name": "Örnek",
        "enabled": "yes",
        "auth": {"api_key_hash": digest(keys["replacement"])},
        "models": {"llm": MODEL},
        "unknown": PRIVATE,
        "task_overrides": {
            "text_rewrite": {
                "primary": {"model": MODEL, "tier": "local"},
                "fallback": None,
            },
            "vision_analyze": {
                "fallback": {
                    "provider": "google",
                    "model": "gemini-3.5-flash",
                    "tier": "cloud",
                }
            },
        },
    }
    saved = await call("PUT", POLICY, json=policy)
    assert saved["enabled"] is True and "unknown" not in saved
    assert await call("GET", POLICY) == saved
    summaries = (await call("GET", TENANTS))["tenants"]
    assert [r["tenant_id"] for r in summaries] == sorted(
        r["tenant_id"] for r in summaries
    )
    assert "api_key_hash" not in str(summaries)
    version, doc = await db.fetchrow(
        "SELECT policy_version,policy_json::text FROM tenant_policies WHERE tenant_id='normal'"
    )
    assert version == 2 and json.loads(doc) == saved
    cache = f"2\n{doc}".encode()
    assert await redis.get(CACHE) == cache and 0 < await redis.ttl(CACHE) <= 900
    await redis.set(CACHE, old_cache)
    await call(
        "GET",
        "/v1/voice/profiles",
        401,
        "UNAUTHORIZED",
        headers=headers(keys["normal"]),
    )
    await call("GET", "/v1/voice/profiles", headers=headers(keys["replacement"]))
    # Same revision with different JSON must never be trusted.
    await redis.set(CACHE, '2\n{"tenant_id":"other","enabled":false}')
    assert await call("GET", POLICY) == saved
    assert await redis.get(CACHE) == cache
    newer = b"9007199254740993\n{}"
    await redis.set(CACHE, newer)
    assert await call("GET", POLICY) == saved
    assert await redis.get(CACHE) == newer
    await redis.set(CACHE, cache)
    [entry] = await db.fetch("SELECT action,tenant_id,details_json FROM audit_log")
    assert entry["action"] == "tenant.policy_sync" and entry["tenant_id"] == "normal"
    assert json.loads(entry["details_json"]) == {"enabled": True, "policy_version": 2}


async def concurrent_sync(client, db, redis):
    async def sync(i):
        response = await client.put(
            OTHER, json={"tenant_id": "other", "display_name": str(i)}
        )
        assert response.status_code == 200 and response.json()["display_name"] == str(i)

    await redis.delete("policy:v2:other")
    await asyncio.gather(*(sync(i) for i in range(8)))
    version, doc = await db.fetchrow(
        "SELECT policy_version,policy_json::text FROM tenant_policies WHERE tenant_id='other'"
    )
    assert version == 8
    assert await redis.get("policy:v2:other") == f"{version}\n{doc}".encode()
    versions = await db.fetch(
        "SELECT details_json FROM audit_log WHERE tenant_id='other'"
    )
    assert sorted(json.loads(row[0])["policy_version"] for row in versions) == list(
        range(1, 9)
    )


async def check(role, context, keys):
    _, url, db, redis = context
    await verify_private_stores(role, db, redis)
    observed = []
    async with ContractClient(base_url=url, trust_env=False, timeout=8) as client:

        async def call(method, path, status=200, code=None, **kwargs):
            response = await client.request(method, path, **kwargs)
            assert response.status_code == status, (
                role,
                len(observed),
                method,
                path,
                status,
                response.status_code,
            )
            assert PRIVATE not in response.text
            assert all(key not in response.text for key in keys.values())
            payload = response.json()
            if code:
                assert payload["detail"]["error"]["code"] == code
            observed.append((method, path, payload))
            return payload

        for auth in ({}, headers(keys["normal"])):
            for method, path in (
                ("GET", TENANTS),
                ("GET", POLICY),
                ("PUT", POLICY),
                ("GET", USAGE),
            ):
                await call(method, path, 401, "UNAUTHORIZED", headers=auth)
        client.headers.update(headers(keys["admin"]))
        await check_usage(call, db)
        await check_validation(call, db, redis, keys)
        await check_rotation(call, db, redis, keys)
        await concurrent_sync(client, db, redis)
        await db.execute("""UPDATE tenant_policies SET policy_json='{"tenant_id":"other","quota":[]}'
                            WHERE tenant_id='other'""")
        for path in (TENANTS, OTHER):
            await call("GET", path, 503, "POLICY_STORE_UNAVAILABLE")
    return observed


async def run():
    async with gateways(44555) as (roles, keys, _), asyncio.TaskGroup() as group:
        keys["replacement"] = secrets.token_hex(32)
        tasks = {
            role: group.create_task(check(role, context, keys))
            for role, context in roles.items()
        }
    upgraded = tasks["upgraded"].result()
    for i, (left, right) in enumerate(
        zip(upgraded, tasks["fresh"].result(), strict=True)
    ):
        assert left == right, (i, left[:2])
    print(
        f"Tenant parity passed for {len(upgraded)} requests and 8 concurrent writes per gateway"
    )


if __name__ == "__main__":
    asyncio.run(run())
