"""Refresh provider model lists from loopback and verify that discovery grants nothing."""

import asyncio
import json
from email.parser import BytesHeaderParser

import yaml

from tests.contract.client import ContractClient
from tests.fixtures.fixture import HIDDEN, encode, fixed_worker
from tests.parity.environment import CLOUD_PROVIDERS, ROLES, ROOT, gateways

LOCK = "platform:model_catalog_refresh"
READ, REFRESH = "/v1/admin/catalog/models", "/v1/admin/catalog/refresh"
TABLES = ("model_catalog", "model_catalog_sources", "model_retirements")
PAGE = """| Model | Retirement date | Recommended replacement |
| --- | --- | --- |
| `old-1`, `<b>x` | January 5, 2027 | `kept-1` |
"""


class Vendors:
    """Serves list requests only. Anything else is an unexpected upstream call."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.calls, self.errors, self.failures = [], [], {}
        self.models = {name: ["kept-1", "old-1"] for name in CLOUD_PROVIDERS}
        self.gate = None
        self.page = (200, PAGE)

    def reply(self, provider, query):
        ids = self.models[provider]
        if provider == "google":
            assert query.startswith("pageSize=1000")
            rows = [
                {
                    "name": f"models/{name}",
                    "displayName": name.upper(),
                    "supportedGenerationMethods": ["generateContent"],
                }
                for name in ids
            ]
            embed = {
                "name": "models/embed",
                "supportedGenerationMethods": ["embedContent"],
            }
            return {"models": [*rows, embed]}
        if provider == "anthropic":
            # Two pages, so a lost cursor would hide a model.
            page = 1 if query == "limit=1000&after_id=kept-1" else 0
            assert page or query == "limit=1000"
            rows = [{"id": name, "display_name": name.upper()} for name in ids]
            return {
                "data": rows[1:] if page else rows[:1],
                "has_more": not page and len(rows) > 1,
                "last_id": rows[0]["id"],
            }
        assert not query
        return {"object": "list", "data": [{"id": name} for name in ids]}

    async def handle(self, reader, writer):
        try:
            first, rest = (await reader.readuntil(b"\r\n\r\n")).split(b"\r\n", 1)
            method, target, _ = first.decode().split()
            path, _, query = target.partition("?")
            provider = path.split("/")[1]
            fields = BytesHeaderParser().parsebytes(rest)
            if path.endswith("/deprecations"):
                # A public page. It must not receive the provider key.
                assert method == "GET" and provider in ("openai", "anthropic", "google")
                assert "fixture-" not in str(fields.items())
                status, text = self.page
                writer.write(
                    f"HTTP/1.1 {status} Test\r\nContent-Length: {len(text)}\r\n"
                    f"Connection: close\r\n\r\n{text}".encode()
                )
                await writer.drain()
                return
            suffix = {"google": "/v1beta/models", "anthropic": "/v1/models"}
            assert (method, path) == (
                "GET",
                f"/{provider}" + suffix.get(provider, "/models"),
            )
            key = "fixture-" + provider
            name, value = {
                "google": ("x-goog-api-key", key),
                "anthropic": ("x-api-key", key),
            }.get(provider, ("authorization", "Bearer " + key))
            assert fields.get_all(name) == [value] and key not in target
            assert "content-length" not in fields
            self.calls.append(provider)
            if self.gate:
                await self.gate.wait()
            status, body = self.failures.get(
                provider, (200, self.reply(provider, query))
            )
            data = encode(body)
            writer.write(
                f"HTTP/1.1 {status} Test\r\nContent-Type: application/json\r\n"
                f"Content-Length: {len(data)}\r\nConnection: close\r\n\r\n".encode()
                + data
            )
            await writer.drain()
        except (
            AssertionError,
            ConnectionError,
            IndexError,
            KeyError,
            ValueError,
        ) as exc:
            self.errors.append(exc)
        finally:
            writer.close()


def index(doc):
    providers = {row["id"]: row for row in doc["providers"]}
    return providers, {
        name: {model["id"]: model for model in row["models"]}
        for name, row in providers.items()
    }


async def check(context, keys, vendors):
    _, url, db, redis = context
    vendors.reset()
    admin = {"Authorization": f"Bearer {keys['admin']}"}

    async def rows():
        return [await db.fetchval(f"SELECT count(*) FROM {t}") for t in TABLES]

    async with ContractClient(base_url=url, trust_env=False, timeout=30) as client:

        async def call(method, path, status=200):
            response = await client.request(method, path, headers=admin)
            assert response.status_code == status, (path, response.status_code)
            assert HIDDEN not in response.text and "fixture-" not in response.text
            return response.json()

        # A denied caller must not reach a provider or change either table.
        for headers in ({}, {"Authorization": f"Bearer {keys['normal']}"}):
            for method, path in (("GET", READ), ("POST", REFRESH)):
                denied = await client.request(method, path, headers=headers)
                assert denied.status_code == 401
        assert not vendors.calls and await rows() == [0, 0, 0]

        doc = await call("GET", READ)
        providers, models = index(doc)
        assert set(providers) == set(CLOUD_PROVIDERS) and not vendors.calls
        assert {p["source"] for p in providers.values()} == {"packaged"}
        assert models["openai"]["gpt-4.1"]["listed"] is None
        used = models["openai"]["gpt-6-luna"]["in_use"]
        assert used["platform_tasks"] == ["text_translate"], used
        assert models["anthropic"]["claude-sonnet-4-6"]["in_use"]["tenants"] == 1
        local = {row["id"]: row for row in doc["local"]}
        bilge = local["bilge-9b-base"]
        assert bilge["kind"] == "base" and bilge["requires_acceptance"]
        assert not bilge["registered"] and local["qwen3-30b-a3b"]["registered"]

        providers, models = index(await call("POST", REFRESH))
        assert sorted(vendors.calls) == sorted([*CLOUD_PROVIDERS, "anthropic"])
        for name in CLOUD_PROVIDERS:
            assert providers[name]["source"] == "live" and not providers[name]["error"]
            assert models[name]["old-1"]["listed"] and "embed" not in models[name]
            # The first list is a baseline, not a set of announcements.
            assert not any(
                m["new"] or m["listed"] is None for m in models[name].values()
            )
        assert models["google"]["kept-1"]["display_name"] == "KEPT-1"
        assert models["openai"]["gpt-4.1"]["listed"] is False
        assert not models["openai"]["kept-1"]["registered"]
        dated = models["openai"]["old-1"]["retirement"]
        assert dated["retires_on"] == "2027-01-05" and dated["confirmed"]
        assert (dated["source"], dated["replacement"]) == ("provider", "kept-1")
        assert models["zai"]["old-1"]["retirement"] is None
        assert not models["google"]["old-1"]["retirement"]["confirmed"]
        read = {name for name, p in providers.items() if p["retirements_read_at"]}
        assert read == {"openai", "anthropic", "google"}
        assert await db.fetchval("SELECT count(*) FROM model_retirements") == 3

        # One provider changes, one rejects the key, one sends an unusable list.
        vendors.models["openai"] = ["kept-1", "fresh-1"]
        vendors.failures = {
            "google": (401, {"error": HIDDEN}),
            "zai": (200, {"data": []}),
            "meta": (503, {"error": HIDDEN}),
        }
        # An unusable page keeps the known dates and is reported.
        vendors.page = (200, "<!doctype html><title>Moved</title>")
        providers, models = index(await call("POST", REFRESH))
        assert models["openai"]["fresh-1"]["new"]
        assert providers["openai"]["retirements_error"] == "invalid_response"
        assert providers["openai"]["retirements_read_at"]
        gone = models["openai"]["old-1"]
        assert gone["retirement"]["retires_on"] == "2027-01-05"
        assert gone["listed"] is False and gone["missing_since"] and not gone["new"]
        for name, label in (
            ("google", "unauthorized"),
            ("zai", "invalid_response"),
            ("meta", "unavailable"),
        ):
            assert providers[name]["error"] == label
            assert providers[name]["refreshed_at"] and models[name]["old-1"]["listed"]

        vendors.models["openai"].append("old-1")
        vendors.failures = {}
        vendors.page = (200, PAGE)
        providers, models = index(await call("POST", REFRESH))
        back = models["openai"]["old-1"]
        assert back["listed"] and not back["missing_since"] and not back["new"]
        assert not providers["google"]["error"]
        assert not providers["openai"]["retirements_error"]

        # Two administrators cannot start overlapping refreshes.
        vendors.gate, before = asyncio.Event(), len(vendors.calls)
        running = asyncio.create_task(call("POST", REFRESH))
        async with asyncio.timeout(5):
            while len(vendors.calls) < before + len(CLOUD_PROVIDERS):
                await asyncio.sleep(0.01)
        conflict = await call("POST", REFRESH, 409)
        assert conflict["detail"]["error"]["code"] == "CATALOG_REFRESH_RUNNING"
        assert len(vendors.calls) == before + len(CLOUD_PROVIDERS)
        vendors.gate.set()
        await running
        assert not await redis.exists(LOCK)

        # A discovered model stays ineligible until it is registered.
        catalog = await call("GET", "/v1/admin/routing/catalog")
        slot = {"tier": "cloud", "provider": "openai", "model": "fresh-1"}
        rejected = await client.put(
            "/v1/admin/routing/catalog",
            headers=admin,
            json={
                "revision": catalog["revision"],
                "sync_tasks": {"text_translate": {"fallback": slot}},
            },
        )
        assert rejected.status_code == 400
        assert await call("GET", "/v1/admin/routing/catalog") == catalog

    audit = await db.fetch(
        "SELECT action,details_json FROM audit_log ORDER BY created_at"
    )
    assert [row["action"] for row in audit] == ["model_catalog.refresh"] * 4
    outcome = json.loads(audit[1]["details_json"])["providers"]
    assert outcome["openai"] == "ok" and outcome["google"] == "unauthorized"
    assert HIDDEN not in str(audit)
    assert not vendors.errors, vendors.errors
    return outcome


def check_library():
    folder = ROOT / "config/models"
    library = yaml.safe_load((folder / "library.yaml").read_text())["library"]
    registry = yaml.safe_load((folder / "registry.yaml").read_text())["registry"]
    ids = [row["id"] for row in library]
    assert len(ids) == len(set(ids))
    # Suggested models must not become routing targets by accident.
    assert not {name for name in ids if name.startswith("bilge")} & set(registry)


async def main():
    check_library()
    vendors = Vendors()
    server = await asyncio.start_server(vendors.handle, "127.0.0.1", 0)
    async with (
        server,
        fixed_worker() as (worker, port),
        gateways(port, cloud_port=server.sockets[0].getsockname()[1]) as (
            roles,
            keys,
            _,
        ),
    ):
        upgraded, fresh = [await check(roles[r], keys, vendors) for r in ROLES]
        assert upgraded == fresh and not worker.calls
    print("Model catalog: 7 provider lists, failures, conflict and denial OK")


if __name__ == "__main__":
    asyncio.run(main())
