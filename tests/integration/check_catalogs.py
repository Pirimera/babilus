"""Differential checks for platform editors, previews and invalidation."""

from __future__ import annotations

import asyncio
import hashlib
import json

import yaml

from tests.contract.client import ContractClient
from tests.fixtures.fixture import fixed_worker
from tests.integration.check_voice_catalog import CHANNEL, admin, config_root
from tests.parity.environment import gateways

PROMPTS = "/v1/admin/prompts/catalog"
EFFECTIVE = "/v1/admin/prompts/effective"


class Compare:
    def __init__(self, client, keys):
        self.client = client
        self.headers = admin(keys)
        self.observed = []

    async def __call__(
        self, path, status=200, code=None, *, method="GET", signed=True, **kwargs
    ):
        response = await self.client.request(
            method, path, headers=self.headers if signed else {}, **kwargs
        )
        assert response.status_code == status, (
            path,
            status,
            response.status_code,
            code,
        )
        data = response.json()
        if code:
            assert data["detail"]["error"]["code"] == code
            assert "private-marker" not in response.text
        self.observed.append(
            (path, status, {k: v for k, v in data.items() if k != "revision"})
        )
        return data


async def prompts(call, db, redis):
    root = config_root(redis) / "prompts"
    target = root / "catalog.yaml"
    original = target.read_bytes()
    for path, method in ((PROMPTS, "GET"), (PROMPTS, "PUT"), (EFFECTIVE, "GET")):
        await call(path, 401, "UNAUTHORIZED", signed=False, method=method)
    initial = await call(PROMPTS)
    revision = initial["revision"]
    assert revision == hashlib.sha256(original).hexdigest()
    assert len(initial["tasks"]) == 15
    for params in (
        {},
        {"task": ""},
        {"task": "text_generate", "locale": "x"},
        {"task": "labels", "tenant_id": ""},
        {"task": "x", "sample_text": "ı" * 2001},
    ):
        await call(EFFECTIVE, 422, "INVALID_REQUEST", params=params)
    await call(
        EFFECTIVE,
        404,
        "TENANT_NOT_SYNCED",
        params={"task": "labels", "tenant_id": "missing"},
    )
    for key in [*initial["catalog_keys"], "feed_classify", "feed_enrich", "unknown"]:
        preview = await call(
            EFFECTIVE,
            params={"task": key, "locale": "TR-tr", "sample_text": "İstanbul"},
        )
        if key == "chat_completions":
            assert preview["messages_preview"] == []
    for body in (
        {"tasks": {}},
        {"revision": revision, "tasks": None},
        {"revision": revision, "tasks": {"text_generate": {"instruction": 123}}},
    ):
        await call(PROMPTS, 422, "INVALID_REQUEST", method="PUT", json=body)
    for tasks in (
        {"private-marker": {}},
        {"text_rewrite": {"locale_overrides": {"xx": "private-marker"}}},
        {"headline": {"instruction": "a" * 8001}},
    ):
        await call(
            PROMPTS,
            400,
            "INVALID_PROMPTS",
            method="PUT",
            json={"revision": revision, "tasks": tasks},
        )
    assert target.read_bytes() == original
    assert not await db.fetchval("SELECT EXISTS(SELECT FROM audit_log)")
    patch = {
        "revision": revision,
        "text_label": " Metin: ",
        "tasks": {
            "text_rewrite": {
                "instruction": " Edit {locale}. ",
                "tone": "casual",
                "style": "short",
                "locale_overrides": {
                    "tr": " Düzenle {locale}. ",
                    "en": None,
                    "ar": "نص",
                },
            },
            "proofread": {"style": None},
        },
    }
    async with redis.pubsub() as changes:
        await changes.subscribe(CHANNEL)
        await changes.get_message(timeout=1)
        updated = await call(PROMPTS, method="PUT", json=patch)
        assert (await changes.get_message(timeout=1))["data"] == b"prompts"
        await call(PROMPTS, 409, "CONFIG_REVISION_CONFLICT", method="PUT", json=patch)
        assert await changes.get_message(timeout=0.05) is None
    assert updated == await call(PROMPTS)
    assert updated["revision"] == hashlib.sha256(target.read_bytes()).hexdigest()
    assert updated["tasks"]["proofread"]["style"] is None
    assert updated["tasks"]["text_rewrite"]["locale_overrides"] == {
        "en": None,
        "tr": "Düzenle {locale}.",
        "ar": "نص",
    }
    assert yaml.safe_load(target.read_bytes())["default"]["text_label"] == "Metin:"
    await db.execute(
        """UPDATE tenant_policies SET policy_json=jsonb_set(policy_json,
           '{prompt_overrides}', $1::jsonb) WHERE tenant_id='normal'""",
        json.dumps(
            {
                "text_rewrite": {
                    "instruction": "Tenant {locale}",
                    "locales": {"tr": {"instruction": "Özel"}},
                }
            }
        ),
    )
    for locale, extra, last in [
        ("TR-tr", {}, "platform.locale.tr"),
        ("en-US", {}, "platform.default"),
        ("ar", {"tenant_id": "normal"}, "tenant.task"),
        ("tr", {"tenant_id": "normal"}, "tenant.locale"),
    ]:
        preview = await call(
            EFFECTIVE, params={"task": "text_rewrite", "locale": locale, **extra}
        )
        assert preview["layers"][-1]["layer"] == last
        assert preview["formatted_instruction"].endswith("Style: short. Tone: casual.")
    [row] = await db.fetch("SELECT * FROM audit_log")
    assert row["action"] == "prompts.update" and row["tenant_id"] == "__platform__"
    assert json.loads(row["details_json"]) == {"task_count": 2}

    # An older split volume must remain untouched until migrated explicitly.
    source = root / "default.yaml"
    assert not source.exists()
    target.rename(source)
    try:
        await call(PROMPTS, 503, "CONFIG_WRITE_UNAVAILABLE")
        await call(PROMPTS, 503, "CONFIG_WRITE_UNAVAILABLE", method="PUT", json=patch)
        assert not target.exists()
    finally:
        source.rename(target)
        target.write_bytes(original)


ROUTING = "/v1/admin/routing/catalog"
ROUTE = "/v1/admin/routing/effective"
CHECK = "/v1/admin/routing/validate"


async def routing(call, db, redis):
    target = config_root(redis) / "models/routing.yaml"
    original = target.read_bytes()
    for path, method in (
        (ROUTING, "GET"),
        (ROUTING, "PUT"),
        (ROUTE, "GET"),
        (CHECK, "POST"),
    ):
        await call(path, 401, "UNAUTHORIZED", signed=False, method=method)
    initial = await call(ROUTING)
    revision = initial["revision"]
    assert revision == hashlib.sha256(original).hexdigest()
    assert initial["sync_tasks"]["audio_tts"]["primary"] == {
        "tier": "local",
        "model": "espeak-ng",
    }
    for params in ({}, {"task": ""}, {"task": "labels", "tenant_id": ""}):
        await call(ROUTE, 422, "INVALID_REQUEST", params=params)
    await call(
        ROUTE,
        404,
        "TENANT_NOT_SYNCED",
        params={"task": "text_generate", "tenant_id": "missing"},
    )
    for task in [
        *sorted(initial["sync_tasks"]),
        *sorted(initial["async_tasks"]),
        "text.summarize",
        "unknown",
    ]:
        await call(ROUTE, params={"task": task})
    for tenant in (
        "normal",
        "disabled",
        "denied",
        "denied-task",
        "fallback",
        "deadline",
    ):
        await call(ROUTE, params={"task": "chat_completions", "tenant_id": tenant})
    cloud = {"enabled": True, "allow_text": True, "allow_vision": True}
    await db.execute(
        """UPDATE tenant_policies SET policy_json=jsonb_set(policy_json,
           '{cloud_fallback}',$1::jsonb) WHERE tenant_id='limited'""",
        json.dumps(cloud),
    )
    for task in ("text_translate", "content_enrich", "vision_analyze"):
        await call(ROUTE, params={"task": task, "tenant_id": "limited"})

    for policy in (
        {},
        {"tenant_id": " "},
        {"tenant_id": "preview", "auth": {"api_key_hash": "private-marker"}},
    ):
        await call(CHECK, 422, "INVALID_REQUEST", method="POST", json=policy)
    primary = {"tier": "local", "model": "qwen3-30b-a3b"}
    for valid, policy in [
        (True, {}),
        (True, {"cloud_fallback": cloud}),
        (True, {"enabled": False}),
        (
            True,
            {
                "task_overrides": {
                    "text_generate": {"primary": primary, "fallback": primary}
                }
            },
        ),
        (False, {"models": {"llm": "unknown"}}),
        (False, {"task_overrides": {"unknown": {"max_ms": 1}}}),
        (False, {"task_overrides": {"text_generate": {"max_ms": 0}}}),
        (
            False,
            {
                "task_overrides": {
                    "text_generate": {
                        "primary": {
                            "tier": "cloud",
                            "provider": "openai",
                            "model": "gpt-4.1-nano",
                        }
                    }
                }
            },
        ),
    ]:
        result = await call(
            CHECK, method="POST", json={"tenant_id": "preview", **policy}
        )
        assert result["valid"] is valid and bool(result["errors"]) != valid
    assert not await db.fetchval(
        "SELECT EXISTS(SELECT FROM tenant_policies WHERE tenant_id='preview')"
    )
    for invalid in (
        {"sync_tasks": None},
        {"unknown": {}},
        {"sync_tasks": {"text_generate": {"stream": True}}},
        {"sync_tasks": {"text_generate": {"model": None}}},
        {"sync_tasks": {"text_generate": {"default_max_ms": True}}},
        {"sync_tasks": {"text_generate": {"default_max_ms": 1.5}}},
        {"sync_tasks": {"text_generate": {"primary": {}}}},
    ):
        await call(
            ROUTING,
            422,
            "INVALID_REQUEST",
            method="PUT",
            json={"revision": revision, **invalid},
        )
    for kind, task, patch in (
        ("sync", "private-marker", {}),
        ("sync", "text_generate", {"default_max_ms": 0}),
        ("sync", "text_generate", {"primary": None}),
        ("sync", "text_generate", {"primary": {"tier": "local", "model": "missing"}}),
        ("sync", "vision_analyze", {"pipeline": {"faces": None}}),
        ("sync", "audio_tts", {"fallback": primary}),
        ("async", "voice_clone", {"model": None}),
        ("async", "image_generate", {"quality_override": "qwen3-30b-a3b"}),
        ("async", "recognize_and_transform", {"pipeline": {}}),
    ):
        await call(
            ROUTING,
            400,
            "INVALID_ROUTING",
            method="PUT",
            json={"revision": revision, f"{kind}_tasks": {task: patch}},
        )
    assert target.read_bytes() == original
    assert not await db.fetchval(
        "SELECT EXISTS(SELECT FROM audit_log WHERE action='routing.update')"
    )
    patch = {
        "revision": revision,
        "sync_tasks": {
            "text_summarize": {"default_max_ms": 12345, "fallback": None},
            "text_generate": {"fallback": primary},
            "vision_analyze": {"pipeline": {"text": " paddleocr-vl-0.9b "}},
        },
        "async_tasks": {"image_generate": {"quality_override": None}},
    }
    async with redis.pubsub() as changes:
        await changes.subscribe(CHANNEL)
        await changes.get_message(timeout=1)
        updated = await call(ROUTING, method="PUT", json=patch)
        assert (await changes.get_message(timeout=1))["data"] == b"routing"
        await call(ROUTING, 409, "CONFIG_REVISION_CONFLICT", method="PUT", json=patch)
        assert await changes.get_message(timeout=0.05) is None
    assert updated == await call(ROUTING)
    assert updated["revision"] == hashlib.sha256(target.read_bytes()).hexdigest()
    assert "quality_override" not in updated["async_tasks"]["image_generate"]
    preview = await call(
        ROUTE, params={"task": "text_summarize", "tenant_id": "normal"}
    )
    assert preview["timeout_ms"] == 12345 and preview["fallback"] is None
    duplicate = await call(ROUTE, params={"task": "text_generate"})
    assert len(duplicate["provider_chain"]) == 1
    [row] = await db.fetch("SELECT * FROM audit_log WHERE action='routing.update'")
    assert row["tenant_id"] == "__platform__"
    assert json.loads(row["details_json"]) == {
        "sync_task_count": 3,
        "async_task_count": 1,
    }
    target.write_bytes(original)


async def main():
    async with fixed_worker() as (worker, port), gateways(port) as (roles, keys, _):
        results = {}
        for role, (_, url, db, redis) in roles.items():
            async with ContractClient(base_url=url, trust_env=False) as client:
                call = Compare(client, keys)
                await prompts(call, db, redis)
                await routing(call, db, redis)
                assert not await db.fetchval("SELECT EXISTS(SELECT FROM usage_daily)")
                results[role] = call.observed
                print(
                    f"{role}: {len(call.observed)} admin catalog and preview requests OK"
                )
        for i, (py, rs) in enumerate(
            zip(results["upgraded"], results["fresh"], strict=True)
        ):
            assert py == rs, (
                i,
                py[:2],
                [k for k, v in py[2].items() if v != rs[2].get(k)],
            )
        assert not worker.calls


if __name__ == "__main__":
    asyncio.run(main())
