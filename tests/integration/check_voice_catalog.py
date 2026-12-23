"""Check revisioned platform defaults using the shared disposable catalog directory."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from pathlib import Path

import yaml

from tests.contract.client import ContractClient
from tests.fixtures.fixture import fixed_worker
from tests.parity.environment import gateways

CATALOG = "/v1/admin/voice/catalog"
CHANNEL = "babilus:config_invalidate"
BASE = b"version: 4\nprofiles: []\noperator_note: keep\n"
PROFILE = {"name": "  Deniz  ", "locale": "TR-tr", "description": "  deneme "}


def config_root(redis):
    root = Path(redis.connection_pool.connection_kwargs["path"]).resolve().parent.parent
    assert root.parent == Path("/tmp") and root.name.startswith("babilus-chat-")
    return root / "config"


def admin(keys):
    return {
        "Authorization": f"Bearer {keys['admin']}",
        "Tailscale-User-Login": "admin@example.test",
    }


async def check(client, keys, db, redis):
    path = config_root(redis) / "voices/default.yaml"
    path.write_bytes(BASE)
    path.chmod(0o640)
    errors = []

    async def call(method="GET", status=200, code=None, *, headers=None, **data):
        result = await client.request(
            method,
            CATALOG,
            headers=admin(keys) if headers is None else headers,
            json=data if method == "PUT" else None,
        )
        assert result.status_code == status, (status, result.status_code, code)
        doc = result.json()
        if code:
            assert (
                doc["detail"]["error"]["code"] == code and str(path) not in result.text
            )
            errors.append((status, doc))
        return doc

    for method in ("GET", "PUT"):
        await call(method, 401, "UNAUTHORIZED", headers={})
        await call(
            method,
            401,
            "UNAUTHORIZED",
            headers={"Authorization": f"Bearer {keys['normal']}"},
        )
    revision = hashlib.sha256(BASE).hexdigest()
    assert await call() == {
        "revision": revision,
        "version": 4,
        "profiles": [],
        "supported_locales": ["tr", "en", "ar"],
    }
    good = {
        "revision": revision,
        "profiles": [
            PROFILE,
            {"name": "yes", "id": " caller ", "locale": "EN-us", "description": None},
        ],
    }
    async with redis.pubsub() as changes:
        await changes.subscribe(CHANNEL)
        assert (await changes.get_message(timeout=1))["type"] == "subscribe"
        for patch in (
            {"revision": revision.upper()},
            {"revision": "a" * 63},
            {"profiles": None},
            {"profiles": [{"name": " "}]},
            {"profiles": [{"name": "ok", "locale": None}]},
        ):
            await call("PUT", 422, "INVALID_REQUEST", **{**good, **patch})
        for profiles in (
            [{"name": "a", "locale": "es"}],
            [{"name": "a", "id": "a" * 65}],
            [{"name": "Ö" * 121}],
            [{"name": "a", "description": "x" * 501}],
            [{"name": "a", "id": "b"}, {"name": "test", "id": " b "}],
        ):
            await call(
                "PUT",
                400,
                "INVALID_VOICE_CATALOG",
                revision=revision,
                profiles=profiles,
            )
        path.parent.chmod(0o555)
        try:
            await call("PUT", 503, "CONFIG_WRITE_UNAVAILABLE", **good)
        finally:
            path.parent.chmod(0o755)
        assert not await db.fetchval("SELECT EXISTS(SELECT FROM audit_log)")
        assert path.read_bytes() == BASE
        assert await changes.get_message(timeout=0.05) is None
        saved = await call("PUT", **good)
        assert (await changes.get_message(timeout=1))["data"] == b"voice"
        assert saved["revision"] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert saved == await call() and saved["version"] == 4
        first = saved["profiles"][0]
        assert re.fullmatch("vd_[0-9a-f]{12}", first["id"])
        assert saved["profiles"] == [
            {
                "name": "Deniz",
                "locale": "tr",
                "description": "deneme",
                "id": first["id"],
            },
            {"name": "yes", "locale": "en", "description": "", "id": "caller"},
        ]
        assert yaml.safe_load(path.read_bytes()) == {
            "version": 4,
            "operator_note": "keep",
            "profiles": saved["profiles"],
        }
        assert path.stat().st_mode & 0o777 == 0o640
        await call("PUT", 409, "CONFIG_REVISION_CONFLICT", **good)
        assert await changes.get_message(timeout=0.05) is None
    [audit] = await db.fetch("SELECT * FROM audit_log")
    assert (
        audit["tenant_id"] == "__platform__" and audit["actor"] == "admin@example.test"
    )
    assert audit["action"] == "voice.catalog.update"
    assert json.loads(audit["details_json"]) == {"profile_count": 2}
    for invalid in (b"version: true\n", b"profiles: [", b"profiles: [{name: test}]"):
        path.write_bytes(invalid)
        await call("GET", 503, "CONFIG_WRITE_UNAVAILABLE")
    path.write_bytes(BASE)
    return errors


async def main():
    async with fixed_worker() as (worker, port), gateways(port) as (roles, keys, _):
        results = {}
        async with ContractClient(trust_env=False) as client:
            for role, (_, url, db, redis) in roles.items():
                async with ContractClient(base_url=url, trust_env=False) as local:
                    results[role] = await check(local, keys, db, redis)
                print(
                    f"{role}: voice catalog, one audited replacement, {len(results[role])} rejections OK"
                )
            assert results["upgraded"] == results["fresh"]
            # Both Rust instances must contend on the same directory lock.
            links = [url + CATALOG for _, url, _, _ in roles.values()]
            revision = hashlib.sha256(BASE).hexdigest()
            replies = await asyncio.gather(
                *(
                    client.put(
                        link,
                        headers=admin(keys),
                        json={"revision": revision, "profiles": [{"name": role}]},
                    )
                    for role, link in zip(roles, links, strict=True)
                )
            )
            assert sorted(r.status_code for r in replies) == [200, 409]
            winner = next(r.json() for r in replies if r.status_code == 200)
            for link in links:
                assert (await client.get(link, headers=admin(keys))).json() == winner
            assert not worker.calls
            print(
                "shared file: one cross-process update accepted, stale update rejected"
            )


if __name__ == "__main__":
    asyncio.run(main())
