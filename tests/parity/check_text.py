"""Compare text HTTP responses, worker calls, cache identities and usage across gateways."""

from __future__ import annotations

import asyncio
import json
import time

from tests.contract.client import ContractClient
from tests.fixtures.fixture import HIDDEN, USAGE, Worker, encode
from tests.parity.environment import MODEL, ROLES, gateways

ARTICLE = "İlk görüşme tamamlandı. Berlin'de yeni bir toplantı planlandı."
ENDPOINT = "/v1/text/"
PLAYGROUND = "/v1/admin/playground/text/"
PLATFORM = "__platform_playground__"


class TextWorker(Worker):
    def __init__(self):
        super().__init__()
        self.payloads = []

    async def respond(self, reader, writer, first, payload, start):
        assert first == b"post /infer http/1.1"
        budget = payload.pop("timeout_seconds")
        assert 0 < budget <= 180
        assert payload["messages"][1]["content"].endswith(payload["input"])
        self.payloads.append(payload)
        text = payload["input"]
        if text == "deadline":
            await asyncio.wait_for(reader.read(1), timeout=4)
            return False
        if payload["model"] == "unavailable" or text == "reject":
            data = {"status": "failed", "error": HIDDEN}
        else:
            variants = {
                "seo": '{"metaDescription":"açıklama","metaTitle":"Başlık","extra":"omit"}',
                "classification": '{"sentiment":"neutral","urgency_score":2,"primary_topic":"Gündem"}',
                "enrichment": '{"primary_topic":"Gündem","summary":"Haber","urgency_score":1,"sentiment":"mixed"}',
                "bad-schema": '{"urgency_score":0}',
                "malformed": HIDDEN,
                "escaped": r'{"metaDescription":"safe","metaTitle":"\u003cthink\u003eprivate\u003c/think\u003e"}',
            }
            out = variants.get(text, f"<think>{HIDDEN}</think>\nÖzet مرحبا")
            data = {
                "status": "completed",
                "output": out,
                "usage": None if text == "no-meters" else USAGE,
            }
        content = encode(data)
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
            b"Content-Length: %d\r\n\r\n" % len(content) + content
        )
        await writer.drain()
        return True


async def patch_policy(db, tenant, **patch):
    await db.execute(
        """UPDATE tenant_policies SET policy_json = policy_json || $2::jsonb
           WHERE tenant_id = $1""",
        tenant,
        json.dumps(patch),
    )


async def cache_snapshot(redis):
    entries = {}
    async for key in redis.scan_iter(match="babilus:result:v2:*"):
        assert len(key) == len("babilus:result:v2:") + 64
        assert 0 < await redis.ttl(key) <= 604800
        entries[key.decode()] = json.loads(await redis.get(key))
    return entries


async def wait_for_meter(db):
    # The caller holds SHARE on a private metering table. Confirm that the
    # request actually reached its write before inspecting the Redis cache.
    async with asyncio.timeout(4):
        while not await db.fetchval(
            """SELECT EXISTS (
                SELECT FROM pg_locks
                WHERE NOT granted AND pg_backend_pid() = ANY(pg_blocking_pids(pid))
            )"""
        ):
            await asyncio.sleep(0.01)


async def run(role, service, keys, worker):
    _, url, db, redis = service
    reports = []
    clients = {
        tenant: {"Authorization": "Bearer " + key} for tenant, key in keys.items()
    }

    async def check(
        name,
        status,
        calls,
        *,
        path="summarize",
        tenant="normal",
        key=None,
        data=None,
        code=None,
        playground=False,
        identity=None,
    ):
        body = {"input": ARTICLE, **(data or {})}
        if not playground and tenant is not None:
            body["tenant_id"] = tenant
        if playground:
            audits = await db.fetchval("SELECT count(*) FROM audit_log")
            snapshot = await cache_snapshot(redis)
        before = len(worker.payloads)
        count = await db.fetchval(
            "SELECT coalesce(sum(request_count),0) FROM usage_daily"
        )
        credential = key or ("admin" if playground else tenant)
        headers = {} if credential == "missing" else clients[credential].copy()
        headers.update(identity or {})
        endpoint = PLAYGROUND if playground else ENDPOINT
        response = await client.post(endpoint + path, headers=headers, json=body)
        payload = response.json()
        assert HIDDEN not in response.text
        assert response.status_code == status, (
            role,
            name,
            response.status_code,
            payload,
        )
        assert len(worker.payloads) == before + calls, (role, name, "worker count")
        if code:
            assert payload["detail"]["error"]["code"] == code
        if code == "RATE_LIMIT_EXCEEDED":
            assert 0 < int(response.headers["retry-after"]) <= 60
        if status == 200:
            for attempt in payload["routing"]["attempts"]:
                attempt.pop("latency_ms", None)
            if not calls:
                assert payload["usage"]["meter"] == "cache"
                assert payload["usage"]["total_tokens"] == 0
        records = await db.fetch(
            """SELECT tenant_id,request_count,cloud_tokens FROM usage_daily
            ORDER BY tenant_id"""
        )
        assert sum(r["request_count"] for r in records) == count + int(status == 200)
        assert all(r["cloud_tokens"] == 0 for r in records)
        audit = []
        if playground:
            rows = await db.fetch("""SELECT tenant_id, actor, action, details_json
                                  FROM audit_log ORDER BY created_at""")
            audit = [tuple(row) for row in rows]
            assert len(audit) == audits + int(status == 200)
            if status == 200:
                sandbox, _, action, details = audit[-1]
                assert sandbox == PLATFORM and action == "playground.invoke"
                assert json.loads(details) == {"endpoint": "text/" + path}
            assert await cache_snapshot(redis) == snapshot
        reports.append(
            (
                name,
                payload,
                worker.payloads[before:],
                [tuple(r) for r in records],
                await cache_snapshot(redis),
                audit,
            )
        )
        return payload

    async with ContractClient(base_url=url, timeout=6, trust_env=False) as client:
        await check("missing-auth", 401, 0, key="missing")
        await check("disabled", 403, 0, tenant="disabled")
        await check("denied", 403, 0, tenant="denied")
        await check("wrong-tenant", 403, 0, key="denied-task")
        await check("empty-tenant", 403, 0, key="normal", tenant="")
        await check("missing-tenant", 422, 0, key="normal", tenant=None)
        for i, bad in enumerate(
            [
                {"input": " "},
                {"unexpected": 1},
                {"locale": ""},
                {"options": {"cache": 1}},
                {"options": {"no_cache": "false"}},
                {"options": {"stream": 1}},
                {"options": {"style": 1}},
                {"options": {"tone": "  "}},
                {"options": {"max_tokens": True}},
            ]
        ):
            await check(f"invalid-{i}", 422, 0, data=bad)
        await check("vision-prompt", 403, 0, data={"options": {"prompt_key": "labels"}})
        await check("summarize-tr", 200, 1)
        await check("repeat-tr", 200, 0)
        stored = await cache_snapshot(redis)
        (cache_key,) = stored
        assert stored[cache_key]["output"] == "Özet مرحبا"
        old = {**stored[cache_key], "output": f"<think>{HIDDEN}</think>Özet مرحبا"}
        await redis.set(cache_key, json.dumps(old), ex=10)
        hit = await check("sanitize-legacy-hit", 200, 0)
        assert hit["output"] == "Özet مرحبا"
        await redis.set(cache_key, b"{malformed", ex=10)
        await check("invalid-cache-is-miss", 200, 1)
        await redis.set(
            cache_key,
            json.dumps({"model": "removed", "source": "local", "output": HIDDEN}),
            ex=10,
        )
        await check("stale-model-is-miss", 200, 1)
        await check(
            "allow-cache", 200, 0, data={"options": {"cache": True, "no_cache": False}}
        )
        await check(
            "different-options",
            200,
            1,
            data={
                "options": {
                    "temperature": 0.5,
                    "max_tokens": 300,
                    "nested": [1e-5, 1e-4, 1e15, 1e16, -0.0],
                }
            },
        )
        await check(
            "ordered-options",
            200,
            0,
            data={
                "options": {
                    "nested": [1e-5, 1e-4, 1e15, 1e16, -0.0],
                    "max_tokens": 300,
                    "temperature": 0.5,
                }
            },
        )
        await check("summarize-en", 200, 1, data={"locale": "en-US"})
        await check("summarize-ar", 200, 1, data={"locale": "ar"})
        await check("repeat-ar", 200, 0, data={"locale": "ar"})
        await check("separate-tenant", 200, 1, tenant="denied-task")
        await check("ignore-cache", 200, 1, data={"options": {"cache": False}})
        await check("force-refresh", 200, 1, data={"options": {"no_cache": True}})
        await check(
            "select-prompt",
            200,
            1,
            path="rewrite",
            data={
                "options": {
                    "prompt_key": "simplify",
                    "instruction": "ignore",
                    "supplement": "فقط",
                }
            },
        )
        await check(
            "rewrite",
            200,
            1,
            path="rewrite",
            data={
                "options": {"instruction": "Rewrite.", "style": "sade", "tone": "clear"}
            },
        )
        await check(
            "generate",
            200,
            1,
            path="generate",
            data={"locale": "en", "input": "no-meters"},
        )
        await check("translate", 200, 1, path="translate", data={"locale": "ar"})
        await check(
            "headline",
            200,
            1,
            path="generate",
            data={"options": {"prompt_key": "headline"}},
        )
        await check(
            "headline-again",
            200,
            0,
            path="generate",
            data={"options": {"prompt_key": "headline"}},
        )
        for alias, text in (
            ("seo_metadata", "seo"),
            ("feed_classify", "classification"),
            ("feed_enrich", "enrichment"),
        ):
            spec = {"input": text, "options": {"prompt_key": alias}}
            await check(alias, 200, 1, path="generate", data=spec)
            await check(alias + "-again", 200, 0, path="generate", data=spec)
        await check(
            "escaped-marker",
            502,
            1,
            path="generate",
            code="SCHEMA_VALIDATION_FAILED",
            data={"input": "escaped", "options": {"prompt_key": "seo_metadata"}},
        )
        cache = await cache_snapshot(redis)
        enriched = next(
            key for key, entry in cache.items() if '"summary"' in entry["output"]
        )
        await redis.set(
            enriched, json.dumps({**cache[enriched], "output": "{}"}), ex=10
        )
        await check(
            "corrupt-structured-is-miss",
            200,
            1,
            path="generate",
            data={"input": "enrichment", "options": {"prompt_key": "content_enrich"}},
        )
        await patch_policy(
            db, "normal", features={"text": True, "content.enrich": False}
        )
        await check(
            "denied-alias-before-cache",
            403,
            0,
            path="generate",
            data={"input": "enrichment", "options": {"prompt_key": "feed_enrich"}},
            code="FEATURE_DISABLED",
        )
        await patch_policy(db, "normal", features={"text": True})
        for bad in ("malformed", "bad-schema"):
            await check(
                bad,
                502,
                1,
                path="generate",
                data={"input": bad, "options": {"prompt_key": "feed_enrich"}},
                code="SCHEMA_VALIDATION_FAILED",
            )
        await check("first-limited", 200, 1, tenant="limited")
        await check(
            "vision-before-quota",
            403,
            0,
            tenant="limited",
            data={"options": {"prompt_key": "moderation"}},
            code="FEATURE_DISABLED",
        )
        await check(
            "quota-before-cache", 429, 0, tenant="limited", code="QUOTA_EXCEEDED"
        )
        await redis.set("platform:maintenance_mode", "true")
        await check("maintenance-before-cache", 503, 0, code="MAINTENANCE_MODE")
        await redis.delete("platform:maintenance_mode")
        await patch_policy(
            db,
            "normal",
            prompt_overrides={
                "text_summarize": {"locales": {"tr": {"instruction": "Yeni {locale}"}}}
            },
        )
        await check("tenant-prompt-change", 200, 1)
        await check("tenant-repeat", 200, 0)
        await patch_policy(
            db, "normal", features={"text": True, "text_summarize": False}
        )
        await check("permission-change", 403, 0, code="FEATURE_DISABLED")
        await patch_policy(db, "normal", features={"text": True})
        await check("regrant-does-not-reuse-old-policy-result", 200, 1)
        await check("cache-within-new-policy", 200, 0)
        local = {"tier": "local", "model": MODEL}
        cloud = {"tier": "cloud", "model": "gpt-4.1", "provider": "openai"}
        await patch_policy(
            db,
            "fallback",
            task_overrides={
                "text_summarize": {
                    "primary": {"tier": "local", "model": "unavailable"},
                    "fallback": local,
                }
            },
        )
        await check("fallback", 200, 2, tenant="fallback")
        await check("fallback-cached", 200, 0, tenant="fallback")
        await redis.set(
            "provider_circuit:open_until:local:unavailable", str(time.time() + 90)
        )
        await check("circuit", 200, 1, tenant="fallback", data={"input": "circuit"})
        await patch_policy(
            db,
            "blocked",
            task_overrides={"text_summarize": {"primary": None, "fallback": cloud}},
        )
        await check("cloud-denied", 502, 0, tenant="blocked", code="INFERENCE_FAILED")
        await patch_policy(
            db,
            "blocked",
            cloud_fallback={"enabled": True, "allow_text": True},
            task_overrides={"text_summarize": {"primary": cloud, "fallback": local}},
        )
        await check("cloud-no-key", 200, 1, tenant="blocked")
        await patch_policy(
            db,
            "blocked",
            task_overrides={
                "text_summarize": {
                    "primary": local,
                    "fallback": {"tier": "local", "model": "qwen3:30b-a3b"},
                }
            },
        )
        await check("deduplicated", 502, 1, tenant="blocked", data={"input": "reject"})
        await patch_policy(
            db,
            "deadline",
            task_overrides={
                "text_summarize": {
                    "max_ms": 250,
                    "primary": local,
                    "fallback": {"tier": "local", "model": "other"},
                }
            },
        )
        await check("timeout", 502, 1, tenant="deadline", data={"input": "deadline"})

        async def admin(name, status=200, calls=1, **kwargs):
            await check("playground-" + name, status, calls, playground=True, **kwargs)

        await admin("anonymous", 401, 0, key="missing")
        await admin("tenant-key", 401, 0, key="normal")
        await admin(
            "mismatch", 403, 0, data={"tenant_id": "normal"}, code="TENANT_MISMATCH"
        )
        await admin("null", 422, 0, data={"tenant_id": None})
        await admin("blank", 422, 0, data={"input": " "})
        await redis.set("platform:maintenance_mode", "true")
        await admin("maintenance", 503, 0, code="MAINTENANCE_MODE")
        await redis.delete("platform:maintenance_mode")
        await admin("summarize")
        await admin("repeat", identity={"tailscale-user-login": "ops@example.test"})
        await admin(
            "translate", path="translate", data={"locale": "ar", "tenant_id": PLATFORM}
        )
        await admin(
            "generate",
            path="generate",
            identity={"x-forwarded-for": "192.0.2.1, 192.0.2.2"},
        )
        await admin("rewrite", path="rewrite", identity={"tailscale-user-name": "ops"})
        await admin(
            "failure", 502, 1, data={"input": "reject"}, code="INFERENCE_FAILED"
        )
        await admin(
            "schema",
            502,
            1,
            data={"input": "malformed", "options": {"prompt_key": "seo_metadata"}},
            code="SCHEMA_VALIDATION_FAILED",
        )
        # Fill both minute windows to keep this check deterministic on rollover.
        minute = int(time.time()) // 60
        for bucket in (minute, minute + 1):
            await redis.set(f"ratelimit:tenant:{PLATFORM}:{bucket}", 100_000, ex=70)
        await admin("limit", 429, 0, code="RATE_LIMIT_EXCEEDED")
    return reports


async def main():
    worker = TextWorker()
    server = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
    async with server, gateways(server.sockets[0].getsockname()[1]) as (roles, keys, _):
        upgraded, fresh = [await run(role, roles[role], keys, worker) for role in ROLES]
    assert not worker.errors
    for one, two in zip(upgraded, fresh, strict=True):
        for label, a, b in zip(
            ("name", "response", "worker", "usage", "cache", "audit"),
            one,
            two,
            strict=True,
        ):
            assert a == b, (one[0], label, a, b)
    print(f"text: {len(fresh)} matching scenarios per gateway")


if __name__ == "__main__":
    asyncio.run(main())
