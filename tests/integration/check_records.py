"""Check feedback, voice metadata, ownership and real PostgreSQL effects on both gateways."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime

from tests.contract.client import ContractClient
from tests.fixtures.fixture import fixed_worker
from tests.parity.environment import gateways

VOICE = "/v1/voice/profiles"
FEEDBACK = "/v1/training/feedback"
TENANT = {"tenant_id": "normal"}
PROFILE = {**TENANT, "name": "  Örnek صوت  "}
RATING = {
    **TENANT,
    "task": "text_rewrite",
    "locale": "ar",
    "input": "هذا نص عربي",
    "model_output": "İlk çıktı",
    "human_correction": "Edited output",
    "rating": 5,
}


async def check(client, keys, db, redis):
    errors = []
    expected_audit = []

    async def call(method, path, status, code=None, *, tenant="normal", **kwargs):
        headers = {"X-Forwarded-For": "forged", "Tailscale-User-Login": "forged"}
        if tenant:
            headers["Authorization"] = f"Bearer {keys[tenant]}"
        response = await client.request(method, path, headers=headers, **kwargs)
        assert response.status_code == status, (
            method,
            path,
            status,
            response.status_code,
        )
        if status == 204:
            assert not response.content
            return None
        value = response.json()
        if code:
            assert value["detail"]["error"]["code"] == code, (method, path, code)
            assert "private-marker" not in response.text
            errors.append((status, value))
        return value

    for method, path, body in [
        ("GET", VOICE, None),
        ("POST", VOICE, PROFILE),
        ("DELETE", f"{VOICE}/vp_other", None),
        ("POST", FEEDBACK, RATING),
        ("GET", FEEDBACK, None),
    ]:
        await call(method, path, 401, "UNAUTHORIZED", tenant=None, json=body)
        await call(method, path, 403, "TENANT_DISABLED", tenant="disabled", json=body)

    for path, body, failures in [
        (
            VOICE,
            PROFILE,
            [
                {"name": " "},
                {"locale": " "},
                {"reference_audio_path": " "},
                {"sample_urls": ["private-marker"]},
                {"metadata": []},
                {"metadata": None},
            ],
        ),
        (
            FEEDBACK,
            RATING,
            [
                {"task": " "},
                {"locale": " "},
                {"unknown": "private-marker"},
                *({"rating": rating} for rating in (0, 6, "4", True, 2.0)),
            ],
        ),
    ]:
        for invalid in failures:
            await call("POST", path, 422, "INVALID_REQUEST", json={**body, **invalid})
        for wrong in ("", "limited"):
            await call(
                "POST", path, 403, "TENANT_MISMATCH", json={**body, "tenant_id": wrong}
            )

    for wrong in ("", "limited"):
        await call("GET", FEEDBACK, 403, "TENANT_MISMATCH", params={"tenant_id": wrong})
    for params in (
        {},
        {**TENANT, "task": " "},
        *({**TENANT, "limit": n} for n in [0, 201, "bad"]),
    ):
        await call("GET", FEEDBACK, 422, "INVALID_REQUEST", params=params)
    for table in ("audit_log", "voice_profiles", "feedback"):
        assert not await db.fetchval(f"SELECT EXISTS(SELECT FROM {table})")

    # These endpoints store metadata only. Maintenance disables inference separately.
    await redis.set("platform:maintenance_mode", "true")
    created = []
    for spec in (
        PROFILE,
        {
            **TENANT,
            "name": "English",
            "locale": "en-US",
            "metadata": {"style": "news", "nested": ["test", 1, None]},
            "reference_audio_path": "opaque-audio-reference",
        },
        {"tenant_id": "limited", "name": "Other"},
    ):
        owner = spec["tenant_id"]
        voice = await call("POST", VOICE, 201, tenant=owner, json=spec)
        assert re.fullmatch("vp_[0-9a-f]{12}", voice["id"])
        assert datetime.fromisoformat(voice["created_at"]).tzinfo
        assert voice == {
            "locale": "tr",
            "metadata": {},
            "reference_audio_path": None,
            **spec,
            "name": spec["name"].strip(),
            "created_at": voice["created_at"],
            "id": voice["id"],
        }
        created.append(voice)
        expected_audit.append(
            (owner, "voice.create", {"name": voice["name"], "profile_id": voice["id"]})
        )
    first, second, foreign = created
    assert await call("GET", VOICE, 200, params={"tenant_id": "limited"}) == {
        "profiles": [second, first]
    }
    await call("DELETE", f"{VOICE}/{foreign['id']}", 404, "PROFILE_NOT_FOUND")
    assert await call("GET", VOICE, 200, tenant="limited") == {"profiles": [foreign]}
    await call("DELETE", f"{VOICE}/{first['id']}", 204)
    expected_audit.append(("normal", "voice.delete", {"profile_id": first["id"]}))
    await call("DELETE", f"{VOICE}/{first['id']}", 404, "PROFILE_NOT_FOUND")
    assert await call("GET", VOICE, 200) == {"profiles": [second]}

    for body in (
        {**TENANT, "task": "text_summarize"},
        RATING,
        {**RATING, "tenant_id": "limited", "locale": "en", "rating": 1},
    ):
        tenant = body["tenant_id"]
        saved = await call("POST", FEEDBACK, 201, tenant=tenant, json=body)
        assert set(saved) == {"id"} and re.fullmatch("fb_[0-9a-f]{12}", saved["id"])
        expected_audit.append(
            (
                tenant,
                "feedback.submit",
                {"task": body["task"], "feedback_id": saved["id"]},
            )
        )
    await redis.delete("platform:maintenance_mode")
    sparse = {k: None for k in RATING} | TENANT | {"task": "text_summarize"}
    for filters, items in [
        ({}, [RATING, sparse]),
        ({"task": RATING["task"]}, [RATING]),
        ({"task": "unknown"}, []),
        ({"limit": 1}, [RATING]),
        ({"limit": 200}, [RATING, sparse]),
    ]:
        shown = await call("GET", FEEDBACK, 200, params={**TENANT, **filters})
        assert shown == {"items": items}
    assert await db.fetchval("SELECT count(*) FROM feedback") == 3
    assert await db.fetchval("SELECT count(*) FROM voice_profiles") == 2
    assert not await db.fetchval("SELECT EXISTS(SELECT FROM usage_daily)")

    for flag in (False, "true", None):
        await db.execute(
            """UPDATE tenant_policies SET policy_json=jsonb_set(policy_json,
               '{features,training_feedback}', $1::jsonb) WHERE tenant_id='normal'""",
            json.dumps(flag),
        )
        await call("GET", FEEDBACK, 403, "FEATURE_DISABLED", params=TENANT)
        await call("POST", FEEDBACK, 403, "FEATURE_DISABLED", json=RATING)
    assert await db.fetchval("SELECT count(*) FROM feedback") == 3
    rows = await db.fetch("SELECT * FROM audit_log ORDER BY created_at")
    assert len(rows) == len(expected_audit)
    for row, (tenant, action, details) in zip(rows, expected_audit, strict=True):
        assert re.fullmatch("aud_[0-9a-f]{12}", row["id"])
        assert row["tenant_id"] == tenant and row["actor"] == f"tenant:{tenant}"
        assert row["action"] == action and json.loads(row["details_json"]) == details
    return errors


async def check_atomic_writes(client, keys, db):
    """Force an audit failure in the disposable Rust schema, then race two deletes."""
    owner = {"tenant_id": "limited"}
    headers = {"Authorization": f"Bearer {keys['limited']}"}
    profile = await db.fetchval(
        "SELECT id FROM voice_profiles WHERE tenant_id='limited'"
    )
    route = f"{VOICE}/{profile}"
    snapshot = """SELECT id FROM voice_profiles UNION ALL SELECT id FROM feedback
                UNION ALL SELECT id FROM audit_log ORDER BY id"""
    before = await db.fetch(snapshot)
    await db.execute(
        "ALTER TABLE audit_log ADD CONSTRAINT reject_audit CHECK (false) NOT VALID"
    )
    try:
        for method, path, payload in [
            ("POST", VOICE, {**PROFILE, **owner}),
            ("POST", FEEDBACK, {**RATING, **owner}),
            ("DELETE", route, None),
        ]:
            result = await client.request(method, path, headers=headers, json=payload)
            assert result.status_code == 503
            assert result.json()["detail"]["error"]["code"] == "STORE_UNAVAILABLE"
            assert "reject_audit" not in result.text
            assert await db.fetch(snapshot) == before
    finally:
        await db.execute("ALTER TABLE audit_log DROP CONSTRAINT reject_audit")
    deletes = await asyncio.gather(
        *(client.delete(route, headers=headers) for _ in range(2))
    )
    assert sorted(r.status_code for r in deletes) == [204, 404]
    assert (
        await db.fetchval(
            """SELECT count(*) FROM audit_log WHERE tenant_id='limited'
           AND action='voice.delete' AND details_json->>'profile_id'=$1""",
            profile,
        )
        == 1
    )
    print("fresh: 3 atomic rollbacks and one audited concurrent deletion OK")


async def main():
    async with fixed_worker() as (worker, port), gateways(port) as (roles, keys, _):
        errors = {}
        for name, (_, url, db, redis) in roles.items():
            async with ContractClient(base_url=url, trust_env=False) as client:
                errors[name] = await check(client, keys, db, redis)
                if name == "fresh":
                    await check_atomic_writes(client, keys, db)
            print(
                f"{name}: 5 record operations, 7 audit events, {len(errors[name])} rejections OK"
            )
        assert errors["upgraded"] == errors["fresh"]
        assert not worker.calls


if __name__ == "__main__":
    asyncio.run(main())
