"""Replace cloud models after a trial, with synthetic providers on loopback."""

import asyncio
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from email.parser import BytesHeaderParser
from pathlib import Path

from tests.contract.client import ContractClient
from tests.fixtures.fixture import HIDDEN, encode, fixed_worker
from tests.parity.check_cloud import OUTPUT, replies
from tests.parity.check_text import patch_policy
from tests.parity.environment import CLOUD_PROVIDERS, ROLES, ROOT, gateways

ROUTES = "/v1/admin/cloud/routes"
RETIRE = "/v1/admin/cloud/retirements"
REFRESH = "/v1/admin/catalog/refresh"
CATALOG = "/v1/admin/routing/catalog"
TRANSLATE, CHAT = "text_translate.fallback", "chat_completions.fallback"
SUMMARY, VISION = "text_summarize.fallback", "vision_analyze.fallback"
LISTS = {
    "openai": ["gpt-6-luna", "gpt-6.5-luna", "gpt-6.5-luna-2026-12-01", "broken-1"],
    "anthropic": ["claude-sonnet-4-6", "claude-sonnet-5-6"],
    "google": ["gemini-3.1-flash-lite", "gemini-3.5-flash", "gemini-3.6-flash"],
}

UNRELATED = "| Model | Shutdown date |\n| --- | --- |\n| `unrelated` | 2030-01-01 |\n"


def day(offset):
    return str(datetime.now(UTC).date() + timedelta(offset))


class Providers:
    def __init__(self):
        self.reset()

    def reset(self):
        self.models = {name: LISTS.get(name, ["kept-1"]) for name in CLOUD_PROVIDERS}
        self.calls, self.errors = [], []
        self.pages, self.gone = {}, set()

    def listing(self, provider):
        ids = self.models[provider]
        if provider == "google":
            method = ["generateContent"]
            return {
                "models": [
                    {"name": "models/" + i, "supportedGenerationMethods": method}
                    for i in ids
                ]
            }
        return {"data": [{"id": i} for i in ids]}

    def answer(self, provider, path, body):
        """Return a status and the records of one reply."""
        model = body.get("model") or path.split("/models/")[1].split(":")[0]
        effort = body.get("reasoning_effort")
        if provider == "google":
            config = body["generationConfig"].get("thinkingConfig", {})
            effort = config.get("thinkingLevel")
        elif provider == "anthropic":
            effort = body.get("thinking", {}).get("type")
        stream = bool(body.get("stream"))
        self.calls.append((model, effort, stream))
        if model in self.gone:
            return 404, [{"error": HIDDEN}]
        if provider == "openai":
            assert body["max_completion_tokens"] > 0 and "max_tokens" not in body
            if model == "broken-1" or effort == "none":
                return 400, [{"error": HIDDEN}]
        if model == "gemini-3.5-flash-lite":
            return 503, [{"error": HIDDEN}]
        if provider == "google" and "inline_data" in str(body):
            part = {"text": '{"ok": true}'}
            candidate = {"content": {"parts": [part]}, "finishReason": "STOP"}
            return 200, [{"candidates": [candidate]}]
        return 200, replies(provider, stream)

    async def handle(self, reader, writer):
        try:
            first, rest = (await reader.readuntil(b"\r\n\r\n")).split(b"\r\n", 1)
            method, path, _ = first.decode().split()
            provider = path.split("/")[1]
            kind = "application/json"
            if path.endswith("/deprecations"):
                status, data = 200, self.pages.get(provider, UNRELATED).encode()
            elif method == "GET":
                status, data = 200, encode(self.listing(provider))
            else:
                size = int(BytesHeaderParser().parsebytes(rest)["content-length"])
                body = json.loads(await reader.readexactly(size))
                status, records = self.answer(provider, path, body)
                data = encode(records[0])
                if status == 200 and body.get("stream"):
                    kind = "text/event-stream"
                    data = b"".join(
                        b"data: "
                        + (b"[DONE]" if r == "[DONE]" else encode(r))
                        + b"\n\n"
                        for r in records
                    )
            writer.write(
                f"HTTP/1.1 {status} T\r\nContent-Type: {kind}\r\n"
                f"Content-Length: {len(data)}\r\nConnection: close\r\n\r\n".encode()
                + data
            )
            await writer.drain()
        except (AssertionError, KeyError, IndexError, ValueError, OSError) as exc:
            self.errors.append(exc)
        finally:
            writer.close()


class Admin:
    def __init__(self, client, keys):
        self.client = client
        self.headers = {"Authorization": f"Bearer {keys['admin']}"}

    async def call(self, method, path, status=200, code=None, **kwargs):
        response = await self.client.request(
            method, path, headers=self.headers, **kwargs
        )
        assert response.status_code == status, (path, response.text)
        assert HIDDEN not in response.text and "fixture-" not in response.text
        body = response.json()
        assert code is None or body["detail"]["error"]["code"] == code, body
        return body

    async def routes(self):
        doc = await self.call("GET", ROUTES)
        return doc["revision"], {row["id"]: row for row in doc["routes"]}

    async def change(self, route, provider, model, status=200, code=None, **extra):
        revision, _ = await self.routes()
        body = {
            "revision": revision,
            "provider": provider,
            "model": model,
            "mode": "notify",
            "successor": None,
            **extra,
        }
        return await self.call("PUT", f"{ROUTES}/{route}", status, code, json=body)

    async def until(self, route, condition):
        async with asyncio.timeout(10):
            while True:
                row = (await self.routes())[1][route]
                if condition(row):
                    return row
                await asyncio.sleep(0.05)


def offline_issues(root):
    """The offline configuration check accepts what the gateway wrote."""
    code = "from tools.ci.catalog import collect_config_issues as c; print(c())"
    env = {**os.environ, "BABILUS_CONFIG_DIR": str(root / "config")}
    command = [sys.executable, "-c", code]
    return subprocess.check_output(command, cwd=ROOT, env=env, text=True).strip()


async def config_root(redis):
    directory = (await redis.config_get("dir"))["dir"]
    return Path(directory).parent


async def check(context, keys, providers):
    _, url, db, redis = context
    providers.reset()
    root = await config_root(redis)
    # Both databases share one configuration directory. Restore it for each role.
    original = (root / "config/models/routing.yaml").read_bytes()
    async with ContractClient(base_url=url, trust_env=False, timeout=60) as client:
        admin = Admin(client, keys)
        for headers in ({}, {"Authorization": f"Bearer {keys['normal']}"}):
            for method, path in (("GET", ROUTES), ("PUT", f"{ROUTES}/{TRANSLATE}")):
                denied = await client.request(method, path, headers=headers)
                assert denied.status_code == 401
        _, rows = await admin.routes()
        assert rows[TRANSLATE]["model"] == "gpt-6-luna"
        assert rows[TRANSLATE]["listed"] is None and not rows[TRANSLATE]["newer"]
        assert "text_translate.primary" not in rows and "device.primary" not in rows
        # A model that no provider list confirms cannot be selected.
        await admin.change(
            TRANSLATE, "openai", "gpt-6.5-luna", 409, "CLOUD_MODEL_UNAVAILABLE"
        )
        assert not providers.calls

        await admin.call("POST", REFRESH)
        revision, rows = await admin.routes()
        assert rows[TRANSLATE]["newer"] == "gpt-6.5-luna"
        assert rows[CHAT]["newer"] == "claude-sonnet-5-6"
        assert rows[SUMMARY]["newer"] is None and rows[SUMMARY]["listed"]
        before = await admin.call("GET", CATALOG)
        for route, provider, model, status, code in (
            (TRANSLATE, "openai", "absent", 409, "CLOUD_MODEL_UNAVAILABLE"),
            (TRANSLATE, "local_llm", "gpt-6.5-luna", 409, "CLOUD_MODEL_UNAVAILABLE"),
            (VISION, "openai", "gpt-6.5-luna", 409, "CLOUD_MODEL_UNAVAILABLE"),
            ("text_translate.primary", "openai", "x", 404, "CLOUD_ROUTE_NOT_FOUND"),
            ("unknown", "openai", "x", 404, "CLOUD_ROUTE_NOT_FOUND"),
        ):
            await admin.change(route, provider, model, status, code)
        stale = {"revision": "0" * 64}
        await admin.change(
            TRANSLATE,
            "openai",
            "gpt-6.5-luna",
            409,
            "CONFIG_REVISION_CONFLICT",
            **stale,
        )
        for bad in (
            {"revision": "x"},
            {"mode": "automatic"},
            {"extra": 1},
            {"successor": {"provider": "openai"}},
        ):
            await admin.change(TRANSLATE, "openai", "gpt-6.5-luna", 422, **bad)
        assert not providers.calls

        # A rejected trial leaves the route and the registrations unchanged.
        await admin.change(TRANSLATE, "openai", "broken-1", 409, "MODEL_TRIAL_FAILED")
        assert [c[:2] for c in providers.calls] == [
            ("broken-1", "none"),
            ("broken-1", "low"),
            ("broken-1", None),
        ]
        assert await admin.call("GET", CATALOG) == before
        assert (await admin.routes())[0] == revision

        providers.calls.clear()
        await admin.change(TRANSLATE, "openai", "gpt-6.5-luna")
        assert providers.calls == [
            ("gpt-6.5-luna", "none", False),
            ("gpt-6.5-luna", "low", False),
        ]
        _, rows = await admin.routes()
        assert rows[TRANSLATE]["model"] == "gpt-6.5-luna"
        assert rows[TRANSLATE]["previous"]["model"] == "gpt-6-luna"
        assert rows[CHAT]["model"] == "claude-sonnet-4-6"
        # The registration covers the changed task only.
        slot = {"tier": "cloud", "provider": "openai", "model": "gpt-6.5-luna"}
        for task, valid in (("text_translate", True), ("chat_completions", False)):
            policy = {"tenant_id": "x", "task_overrides": {task: {"fallback": slot}}}
            verdict = await admin.call(
                "POST", "/v1/admin/routing/validate", json=policy
            )
            assert verdict["valid"] is valid, verdict
        # Reloading and validating the stored file repeats the startup check.
        current = await admin.call("GET", CATALOG)
        await admin.call("PUT", CATALOG, json={"revision": current["revision"]})
        assert offline_issues(root) == "[]"

        # Tenant consent still decides whether the new model may be called.
        params = {"tenant_id": "normal", "task": "text_translate"}
        path = "/v1/admin/routing/effective"
        chain = (await admin.call("GET", path, params=params))["provider_chain"]
        assert [entry["tier"] for entry in chain] == ["local"]
        providers.calls.clear()
        await patch_policy(
            db,
            "normal",
            cloud_fallback={"enabled": True, "allow_text": True},
            task_overrides={"text_translate": {"primary": slot}},
        )
        response = await client.post(
            "/v1/text/translate",
            headers={"Authorization": f"Bearer {keys['normal']}"},
            json={"tenant_id": "normal", "input": "Merhaba", "locale": "en"},
        )
        assert response.status_code == 200 and OUTPUT in response.text, response.text
        assert providers.calls == [("gpt-6.5-luna", "low", False)]

        previous = rows[TRANSLATE]["previous"]
        await admin.change(TRANSLATE, previous["provider"], previous["model"])
        assert (await admin.routes())[1][TRANSLATE]["model"] == "gpt-6-luna"

        # Vision uses an image trial.
        providers.calls.clear()
        await admin.change(VISION, "google", "gemini-3.6-flash")
        assert providers.calls == [("gemini-3.6-flash", "minimal", False)]

        # Enabling automatic updates alone sends nothing. A refresh applies them.
        providers.calls.clear()
        await admin.change(CHAT, "anthropic", "claude-sonnet-4-6", mode="newest")
        await admin.change(SUMMARY, "google", "gemini-3.1-flash-lite", mode="newest")
        assert not providers.calls
        providers.models["google"] = [*LISTS["google"], "gemini-3.5-flash-lite"]
        await admin.call("POST", REFRESH)
        row = await admin.until(CHAT, lambda r: r["model"] == "claude-sonnet-5-6")
        assert (
            row["mode"] == "newest" and row["previous"]["model"] == "claude-sonnet-4-6"
        )
        row = await admin.until(SUMMARY, lambda r: r["last_failure"])
        assert row["model"] == "gemini-3.1-flash-lite" and row["mode"] == "newest"
        assert row["last_failure"]["model"] == "gemini-3.5-flash-lite"
        assert row["last_failure"]["error"] == "unavailable"
        # Chat is also tried as a stream.
        assert ("claude-sonnet-5-6", "disabled", True) in providers.calls
        assert (await admin.routes())[1][TRANSLATE]["model"] == "gpt-6-luna"
        assert offline_issues(root) == "[]"

        # A manual return stops automatic updates of that route.
        await admin.change(CHAT, "anthropic", "claude-sonnet-4-6")
        row = (await admin.routes())[1][CHAT]
        assert row["mode"] == "notify" and row["newer"] == "claude-sonnet-5-6"

    audit = await db.fetch(
        """SELECT actor,details_json FROM audit_log
           WHERE action='cloud_route.update' ORDER BY created_at"""
    )
    actors = [row["actor"] for row in audit]
    assert len(actors) == 7 and actors.count("automatic-update") == 1, actors
    assert HIDDEN not in str(audit)
    assert not providers.errors, providers.errors
    (root / "config/models/routing.yaml").write_bytes(original)
    return actors


async def check_retirement(context, keys, providers):
    """A retiring model gives way to its approved successor, and to nothing else."""
    _, url, db, redis = context
    providers.reset()
    root = await config_root(redis)
    original = (root / "config/models/routing.yaml").read_bytes()
    providers.pages = {
        "openai": "| Shutdown date | Affected model | Recommended replacement |\n"
        f"| --- | --- | --- |\n| **{day(10)}** | `gpt-6-luna` | `gpt-6.5-luna` |\n",
        "anthropic": "| Model | Tentative retirement date |\n| --- | --- |\n"
        "| claude-sonnet-4-6 | Not sooner than January 5, 2026 |\n",
    }
    luna, sonnet = [
        {"provider": provider, "model": model}
        for provider, model in (
            ("openai", "gpt-6.5-luna"),
            ("anthropic", "claude-sonnet-5-6"),
        )
    ]
    async with ContractClient(base_url=url, trust_env=False, timeout=60) as client:
        admin = Admin(client, keys)

        async def keep(route, mode="successor", successor=None, *args):
            """Change only the settings of a route."""
            row = (await admin.routes())[1][route]
            choice = {"mode": mode, "successor": successor}
            return await admin.change(
                route, row["provider"], row["model"], *args, **choice
            )

        async def settled():
            await admin.call("POST", REFRESH)
            await asyncio.sleep(0.7)
            return (await admin.routes())[1]

        # The default mode without a successor warns and sends nothing.
        rows = await settled()
        row = rows[TRANSLATE]
        assert row["mode"] == "successor" and row["model"] == "gpt-6-luna"
        assert row["successor"] is None and row["switch_on"] is None
        assert row["retirement"] == {
            "retires_on": day(10),
            "days_left": 10,
            "confirmed": True,
            "source": "provider",
            "replacement": "gpt-6.5-luna",
        }
        assert not rows[CHAT]["retirement"]["confirmed"]
        assert rows[CHAT]["retirement"]["days_left"] < 0
        assert not providers.calls

        # Approval needs a listed model that passes a trial and does not retire.
        broken = {"provider": "openai", "model": "broken-1"}
        await keep(TRANSLATE, "successor", broken, 409, "MODEL_TRIAL_FAILED")
        absent = {"provider": "openai", "model": "absent"}
        await keep(TRANSLATE, "successor", absent, 409, "CLOUD_MODEL_UNAVAILABLE")
        retiring = {"provider": "openai", "model": "gpt-6-luna"}
        await keep(CHAT, "successor", retiring, 409, "CLOUD_MODEL_UNAVAILABLE")
        revision, rows = await admin.routes()
        assert rows[TRANSLATE]["successor"] is None
        body = {
            "revision": revision,
            "provider": "openai",
            "model": "gpt-6-luna",
            "mode": "successor",
        }
        await admin.call("PUT", f"{ROUTES}/{TRANSLATE}", 422, json=body)

        # A successor may come from another provider. Approval changes no traffic.
        providers.calls.clear()
        await keep(TRANSLATE, "successor", sonnet)
        await keep(CHAT, "successor", sonnet)
        assert {call[0] for call in providers.calls} == {"claude-sonnet-5-6"}
        row = (await admin.routes())[1][TRANSLATE]
        assert row["model"] == "gpt-6-luna" and row["switch_on"] == day(-4)
        assert row["successor"] == {**sonnet, "eligible": True}
        # Saving an approved successor again needs no second trial.
        providers.calls.clear()
        await keep(TRANSLATE, "notify", sonnet)
        rows = await settled()
        assert rows[TRANSLATE]["model"] == "gpt-6-luna" and not providers.calls
        assert rows[TRANSLATE]["switch_on"] is None

        await keep(TRANSLATE, "successor", sonnet)
        rows = await settled()
        row = rows[TRANSLATE]
        assert row["model"] == "claude-sonnet-5-6" and row["mode"] == "successor"
        assert row["previous"]["model"] == "gpt-6-luna" and row["successor"] is None
        # "Not sooner than" has passed. It is still no confirmed date.
        assert rows[CHAT]["model"] == "claude-sonnet-4-6"

        # An administrator can enter a date. It wins over the provider's page.
        date = {**sonnet, "retires_on": day(1)}
        denied = await client.put(
            RETIRE, headers={"Authorization": f"Bearer {keys['normal']}"}, json=date
        )
        assert denied.status_code == 401
        await admin.call(
            "PUT",
            RETIRE,
            404,
            "CLOUD_MODEL_NOT_FOUND",
            json={**date, "model": "absent"},
        )
        for bad in ("2027-2-1", "2027-02-30", "soon", 1):
            await admin.call("PUT", RETIRE, 422, json={**date, "retires_on": bad})
        await admin.call("PUT", RETIRE, 422, json=sonnet)
        await admin.call("PUT", RETIRE, json=date)
        await keep(TRANSLATE, "successor", luna)
        row = (await admin.routes())[1][TRANSLATE]
        assert row["retirement"]["source"] == "manual"

        # A failed trial keeps the route, is reported and is repeated later.
        providers.gone = {"gpt-6.5-luna"}
        row = (await settled())[TRANSLATE]
        assert row["model"] == "claude-sonnet-5-6"
        assert row["last_failure"]["error"] == "not_found"
        providers.gone = set()
        row = (await settled())[TRANSLATE]
        assert row["model"] == "gpt-6.5-luna" and row["last_failure"] is None
        await admin.call("PUT", RETIRE, json={**date, "retires_on": None})

        # An unlisted model is replaced only when it no longer answers.
        flash = {"provider": "google", "model": "gemini-3.6-flash"}
        await keep(VISION, "successor", flash)
        providers.models["google"] = ["gemini-3.1-flash-lite", "gemini-3.6-flash"]
        row = (await settled())[VISION]
        assert row["listed"] is False and row["model"] == "gemini-3.5-flash"
        providers.gone = {"gemini-3.5-flash"}
        assert (await settled())[VISION]["model"] == "gemini-3.6-flash"
        assert offline_issues(root) == "[]"

    audit = await db.fetch(
        """SELECT details_json->>'reason' AS reason FROM audit_log
           WHERE action='cloud_route.update' AND actor='automatic-update'
           ORDER BY created_at"""
    )
    reasons = [row["reason"] for row in audit]
    assert reasons == ["newer_version", "retirement", "retirement", "not_served"]
    dates = await db.fetchval(
        "SELECT count(*) FROM audit_log WHERE action='model_retirement.update'"
    )
    assert dates == 2 and not providers.errors, providers.errors
    (root / "config/models/routing.yaml").write_bytes(original)
    return reasons


async def check_device(context, keys, providers):
    """A CPU profile routes every text task through its own two slots."""
    _, url, _, redis = context
    providers.reset()
    root = await config_root(redis)
    async with ContractClient(base_url=url, trust_env=False, timeout=60) as client:
        admin = Admin(client, keys)
        await admin.call("POST", REFRESH)
        _, rows = await admin.routes()
        assert rows["device.primary"]["model"] == "claude-sonnet-4-6"
        assert rows[TRANSLATE]["overridden_by_device"]
        assert not rows[VISION]["overridden_by_device"]
        await admin.change("device.primary", "anthropic", "claude-sonnet-5-6")
        catalog = await admin.call("GET", CATALOG)
        primary = catalog["device_text_routing"]["primary"]
        assert primary["model"] == "claude-sonnet-5-6"
        await admin.call("PUT", CATALOG, json={"revision": catalog["revision"]})
        assert offline_issues(root) == "[]"
    assert not providers.errors, providers.errors


async def main():
    providers = Providers()
    server = await asyncio.start_server(providers.handle, "127.0.0.1", 0)
    cloud = server.sockets[0].getsockname()[1]
    async with server, fixed_worker() as (worker, port):
        async with gateways(port, cloud_port=cloud) as (roles, keys, _):
            upgraded, fresh = [await check(roles[r], keys, providers) for r in ROLES]
            assert upgraded == fresh
            upgraded, fresh = [
                await check_retirement(roles[r], keys, providers) for r in ROLES
            ]
            assert upgraded == fresh
        async with gateways(
            port, cloud_port=cloud, device_profile="vps-cpu", include_upgraded=False
        ) as (roles, keys, _):
            await check_device(roles["fresh"], keys, providers)
        assert not worker.calls
    print(
        "Cloud routes: trials, return, newer versions, retirement, successors and denials OK"
    )


if __name__ == "__main__":
    asyncio.run(main())
