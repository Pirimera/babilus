"""Two applications of one tenant, from issued secret to signed delivery.

Each application owns its jobs. Rotation keeps them, narrowing and revocation reach
queued, running and undelivered work, and the tenant key keeps working beside them.
"""

import asyncio
import json
import os
import sys
from collections import defaultdict
from contextlib import contextmanager
from tempfile import TemporaryFile

from tests.contract.client import ContractClient
from tests.e2e.check_consumer import Pipeline
from tests.parity.check_text import patch_policy
from tests.parity.consumer import consume
from tests.parity.environment import MODEL, ROLES, gateways

SUBMIT = "/v1/jobs/submit"
QUOTE = "capability.evidence.quote@1.0.0"
TEXT = "enrichment"
REPEATED = "rotation"
MISSING = "00000000-0000-4000-8000-000000000000"


def path(tenant="normal", *parts):
    return "/".join((f"/v1/admin/tenants/{tenant}/access", *parts))


@contextmanager
def captured_stderr():
    """Collect the logs of every process started inside the block."""
    saved = os.dup(2)
    with TemporaryFile() as log:
        os.dup2(log.fileno(), 2)
        try:
            yield log
        finally:
            os.dup2(saved, 2)
            os.close(saved)
            log.seek(0)
            sys.stderr.write(log.read().decode(errors="replace"))


class Applications:
    def __init__(self, service, client, keys, pipeline, port):
        self.service, self.client, self.keys = service, client, keys
        _, _, self.db, self.redis = service
        self.pipeline, self.port = pipeline, port
        self.secrets = []

    async def call(self, method, url, status=200, code=None, *, key=None, **kwargs):
        response = await self.client.request(
            method,
            url,
            headers={"Authorization": "Bearer " + (key or self.keys["admin"])},
            **kwargs,
        )
        assert response.status_code == status, (
            method,
            url,
            status,
            response.status_code,
            response.text,
        )
        payload = response.json() if response.content else None
        if status == 201 and "/access" in url:
            assert response.headers["cache-control"] == "no-store"
            self.secrets.append(payload["secret"])
        else:
            assert all(secret not in response.text for secret in self.secrets)
        if code:
            assert payload["detail"]["error"]["code"] == code, payload
        return payload

    async def create(self, name, permissions, tenant="normal"):
        made = await self.call(
            "POST", path(tenant), 201, json={"name": name, "permissions": permissions}
        )
        assert made["access"]["status"] == "active"
        assert [s["secret_id"] for s in made["access"]["secrets"]] == [
            made["secret_id"]
        ]
        return made["access"]["access_id"], made["secret_id"], made["secret"]

    async def submit(self, key, status=202, code=None, tenant="normal", **changes):
        body = {
            "tenant_id": tenant,
            "job_type": "content.enrich",
            "callback_url": "https://receiver.invalid/receive",
            "callback_secret": self.pipeline.secret,
            "input_urls": [],
            "options": {"input": TEXT, "no_cache": True},
            **changes,
        }
        done = await self.call("POST", SUBMIT, status, code, key=key, json=body)
        return done.get("job_id")

    async def visible(self, key, tenant="normal"):
        listed = await self.call(
            "GET", "/v1/jobs", key=key, params={"tenant_id": tenant}
        )
        return {job["job_id"] for job in listed["jobs"]}

    async def state(self, job, *statuses):
        async with asyncio.timeout(15):
            while True:
                row = await self.db.fetchrow(
                    "SELECT status,error_message FROM jobs WHERE id=$1", job
                )
                if row["status"] in statuses:
                    return row["error_message"]
                await asyncio.sleep(0.03)

    async def delivery(self, job, state=None, attempts=0):
        async with asyncio.timeout(20):
            while not await self.db.fetchval(
                """SELECT EXISTS(SELECT FROM job_deliveries d JOIN jobs j USING (run_id)
                   WHERE j.id=$1 AND d.attempts>=$2 AND ($3::text IS NULL OR d.state=$3))""",
                job,
                attempts,
                state,
            ):
                await asyncio.sleep(0.03)

    def consumer(self):
        return consume(self.service, self.keys, self.port, self.port)


async def administration(app):
    normal = app.keys["normal"]
    for key in (normal, "babilus_app_" + "x" * 43):
        await app.call("GET", path(), 401, "UNAUTHORIZED", key=key)
        await app.call("POST", path(), 401, "UNAUTHORIZED", key=key)
        await app.call("PATCH", path("normal", MISSING), 401, "UNAUTHORIZED", key=key)
        await app.call("DELETE", path("normal", MISSING), 401, "UNAUTHORIZED", key=key)
        for parts in (("rotate",), ("secrets", MISSING)):
            await app.call(
                "POST" if parts == ("rotate",) else "DELETE",
                path("normal", MISSING, *parts),
                401,
                "UNAUTHORIZED",
                key=key,
            )
    valid = {"name": "Haber CMS", "permissions": ["content_enrich"]}
    for change in (
        {"name": " "},
        {"name": "x" * 81},
        {"permissions": []},
        {"permissions": ["text"]},
        {"permissions": ["*"]},
        {"permissions": ["content_enrich", "content_enrich"]},
        {"secret": "chosen-by-caller"},
    ):
        await app.call("POST", path(), 422, "INVALID_REQUEST", json=valid | change)
    await app.call("GET", path("unknown"), 404, "TENANT_NOT_SYNCED")
    await app.call("POST", path("unknown"), 404, "TENANT_NOT_SYNCED", json=valid)
    for method, parts, body in (
        ("PATCH", (), {"disabled": True}),
        ("DELETE", (), None),
        ("POST", ("rotate",), None),
        ("DELETE", ("secrets", MISSING), None),
    ):
        await app.call(
            method, path("normal", MISSING, *parts), 404, "ACCESS_NOT_FOUND", json=body
        )
    assert await app.call("GET", path()) == {"access": []}
    assert not await app.db.fetchval("SELECT count(*) FROM audit_log")


async def isolation(app, first, second, foreign):
    """Equal idempotency keys and bodies never lead to another owner's job."""
    owners = {
        "first": (first, "normal"),
        "second": (second, "normal"),
        "tenant": (app.keys["normal"], "normal"),
        "foreign": (foreign, "fallback"),
    }
    jobs = {
        name: await app.submit(key, tenant=tenant, idempotency_key="same")
        for name, (key, tenant) in owners.items()
    }
    assert len(set(jobs.values())) == 4
    for name, (key, tenant) in owners.items():
        again = await asyncio.gather(
            *(app.submit(key, tenant=tenant, idempotency_key="same") for _ in range(4))
        )
        assert set(again) == {jobs[name]}
        await app.submit(
            key,
            409,
            "IDEMPOTENCY_CONFLICT",
            tenant,
            idempotency_key="same",
            priority="low",
        )
        assert await app.visible(key, tenant) == {jobs[name]}
        for other, job in jobs.items():
            url = f"/v1/jobs/{job}"
            if other == name:
                assert (await app.call("GET", url, key=key))["job_id"] == job
                await app.call("POST", url + "/ensure-enqueued", key=key)
                continue
            for method, target in (
                ("GET", url),
                ("DELETE", url),
                ("POST", url + "/ensure-enqueued"),
            ):
                await app.call(method, target, 404, "JOB_NOT_FOUND", key=key)
    await app.submit(first, 403, "TENANT_MISMATCH", tenant="fallback")
    # A tenant administrator path does not reach the records of another tenant.
    [record] = (await app.call("GET", path("fallback")))["access"]
    await app.call(
        "DELETE", path("normal", record["access_id"]), 404, "ACCESS_NOT_FOUND"
    )
    assert await app.db.fetchval("SELECT count(*) FROM jobs") == 4
    for name, (key, _) in owners.items():
        await app.call("DELETE", f"/v1/jobs/{jobs[name]}", 204, key=key)


async def permissions(app, access, key):
    """A record lists what it may use. It cannot reopen what the tenant closed."""
    text = {"tenant_id": "normal", "input": TEXT, "locale": "tr"}
    before = len(app.pipeline.calls)
    for url in ("/v1/text/rewrite", "/v1/text/summarize", "/v1/text/embed"):
        await app.call("POST", url, 403, "FEATURE_DISABLED", key=key, json=text)
    for method, url, extra in (
        ("GET", "/v1/voice/profiles", {}),
        ("GET", "/v1/training/feedback", {"params": {"tenant_id": "normal"}}),
        (
            "POST",
            f"/v1/runs/{MISSING}/outcomes",
            {"json": {"event_id": MISSING, "decision": "accepted"}},
        ),
    ):
        await app.call(method, url, 403, "FEATURE_DISABLED", key=key, **extra)

    # Model comparison is an administrator tool, whatever the record lists.
    evaluate = "/v1/admin/playground/capabilities/publishing.proofread"
    draft = {
        "model": MODEL,
        "run": {
            "version": "0.1.0",
            "locale": "tr",
            "input": {"title": TEXT, "body": TEXT},
        },
    }
    await app.call(
        "PATCH",
        path("normal", access),
        json={"permissions": ["capability.publishing.proofread@0.1.0"]},
    )
    await app.call("GET", evaluate + "/versions/0.1.0", 401, "UNAUTHORIZED", key=key)
    await app.call("POST", evaluate + "/run", 401, "UNAUTHORIZED", key=key, json=draft)

    # Speech itself is allowed, but a stored voice belongs to the whole tenant.
    await app.call("PATCH", path("normal", access), json={"permissions": ["audio_tts"]})
    speech = {"tenant_id": "normal", "text": TEXT, "voice_profile_id": MISSING}
    url = "/v1/audio/tts"
    await app.call("POST", url, 403, "FEATURE_DISABLED", key=key, json=speech)
    await app.call(
        "POST",
        url,
        404,
        "VOICE_PROFILE_NOT_FOUND",
        key=app.keys["normal"],
        json=speech,
    )

    async def capabilities(credential):
        found = await app.call("GET", "/v1/capabilities", key=credential)
        return [item["capability_id"] for item in found["capabilities"]]

    run = {
        "version": "1.0.0",
        "locale": "tr",
        "sources": [{"ref": "a@1", "text": "Toplantı 10 Mayıs."}],
        "input": {"quote": "10 Mayıs"},
    }
    quote = "/v1/capabilities/evidence.quote/run"
    await app.call("PATCH", path("normal", access), json={"permissions": [QUOTE]})
    # The record lists the capability, the tenant has not granted it.
    assert await capabilities(key) == []
    await app.call("POST", quote, 404, "CAPABILITY_NOT_FOUND", key=key, json=run)
    await patch_policy(app.db, "normal", features={QUOTE: True})
    assert await capabilities(key) == ["evidence.quote"]
    await app.call("POST", quote, key=key, json=run)
    # The tenant grant alone does not reach a record without it.
    await app.call(
        "PATCH", path("normal", access), json={"permissions": ["content_enrich"]}
    )
    assert await capabilities(key) == []
    assert await capabilities(app.keys["normal"]) == ["evidence.quote"]
    await app.call("POST", quote, 404, "CAPABILITY_NOT_FOUND", key=key, json=run)

    await patch_policy(app.db, "normal", features={"content_enrich": False})
    await app.submit(key, 403, "FEATURE_DISABLED")
    await patch_policy(app.db, "normal", features={"content_enrich": True})
    assert len(app.pipeline.calls) == before


async def rotation(app, access, old_id, old):
    """One queued job survives the change of its application's secret."""
    job = await app.submit(old, idempotency_key=REPEATED)
    url = path("normal", access, "rotate")
    for bad in (-1, 604801, "60"):
        await app.call(
            "POST", url, 422, "INVALID_REQUEST", json={"overlap_seconds": bad}
        )
    results = await asyncio.gather(
        *(
            app.client.post(
                url,
                json={"overlap_seconds": 600},
                headers={"Authorization": "Bearer " + app.keys["admin"]},
            )
            for _ in range(4)
        )
    )
    assert sorted(r.status_code for r in results) == [201, 409, 409, 409]
    issued = next(r.json() for r in results if r.status_code == 201)
    new = issued["secret"]
    app.secrets.append(new)
    assert [s["status"] for s in issued["access"]["secrets"]] == ["active", "active"]
    assert issued["access"]["secrets"][0]["expires_at"] is None
    for key in (old, new):
        assert await app.visible(key) >= {job}
        assert await app.submit(key, idempotency_key=REPEATED) == job
    await app.db.execute(
        "UPDATE app_access_secrets SET expires_at=now() WHERE id=$1::text::uuid", old_id
    )
    await app.submit(old, 401, "UNAUTHORIZED", idempotency_key=REPEATED)
    assert await app.submit(new, idempotency_key=REPEATED) == job
    async with app.consumer():
        await app.state(job, "completed")
        await app.delivery(job, "delivered")
    # The callback carries the application's own key.
    event = json.loads(app.pipeline.deliveries[job][-1])
    assert event["idempotency_key"] == REPEATED
    view = await app.call("GET", f"/v1/jobs/{job}", key=new)
    assert view["status"] == "completed" and view["result"]["enrichment"]
    [record] = [
        r for r in (await app.call("GET", path()))["access"] if r["access_id"] == access
    ]
    assert [s["status"] for s in record["secrets"]] == ["active", "expired"]
    assert all(s["last_used_at"] for s in record["secrets"])
    return issued["secret_id"], new


async def leaked_secret(app, access, leaked_id, leaked):
    """Queued work of a leaked secret waits for a review. Other work continues."""
    held = await app.submit(leaked)
    fresh = await app.call("POST", path("normal", access, "rotate"), 201)
    clean = await app.submit(fresh["secret"])
    calls = len(app.pipeline.calls)
    for _ in range(2):
        await app.call("DELETE", path("normal", access, "secrets", leaked_id))
    await app.call("GET", f"/v1/jobs/{held}", 401, "UNAUTHORIZED", key=leaked)
    async with app.consumer():
        assert await app.state(held, "completed", "failed") == "Job rejected"
        await app.delivery(clean, "delivered")
        await app.delivery(held, attempts=2)
        assert held not in app.pipeline.deliveries
        assert len(app.pipeline.calls) == calls + 1
        await app.call("POST", f"/v1/admin/jobs/{held}/requeue")
        await app.state(held, "completed")
        await app.delivery(held, "delivered")
    assert await app.visible(fresh["secret"]) >= {held, clean}
    return fresh["secret"]


async def disabled_record(app, access, key):
    """Pausing blocks requests, queued jobs and callbacks. Narrowing blocks queued jobs."""
    url = path("normal", access)
    app.pipeline.decline_first = True
    delivering = await app.submit(key)
    async with app.consumer():
        await app.delivery(delivering, attempts=1)
        await app.call("PATCH", url, json={"disabled": True})
        await app.delivery(delivering, attempts=2)
        assert len(app.pipeline.deliveries[delivering]) == 1
        await app.call("GET", f"/v1/jobs/{delivering}", 403, "ACCESS_DISABLED", key=key)
        await app.call("PATCH", url, json={"disabled": False})
        await app.delivery(delivering, "delivered")
    calls = len(app.pipeline.calls)
    paused = await app.submit(key)
    await app.call("PATCH", url, json={"disabled": True})
    async with app.consumer():
        assert await app.state(paused, "completed", "failed") == "Job rejected"
    await app.call("PATCH", url, json={"disabled": False})
    assert (await app.call("GET", f"/v1/jobs/{paused}", key=key))["status"] == "failed"
    narrowed = await app.submit(key)
    await app.call("PATCH", url, json={"permissions": ["text_summarize"]})
    async with app.consumer():
        assert await app.state(narrowed, "completed", "failed") == "Job rejected"
    await app.call("PATCH", url, json={"permissions": ["content_enrich"]})
    assert len(app.pipeline.calls) == calls


async def revoked_record(app, access, key, second):
    """Revocation stops a running job. The other application notices nothing."""
    url = path("normal", access)
    running = await app.submit(key)
    app.pipeline.stall = True
    app.pipeline.stalled.clear()
    async with app.consumer():
        await asyncio.wait_for(app.pipeline.stalled.wait(), 10)
        for _ in range(2):
            assert (await app.call("DELETE", url))["status"] == "revoked"
        assert await app.state(running, "completed", "failed") == "Job rejected"
        app.pipeline.stall = False
        await app.call("GET", f"/v1/jobs/{running}", 401, "UNAUTHORIZED", key=key)
        await app.call("PATCH", url, 409, "ACCESS_REVOKED", json={"disabled": False})
        await app.call("POST", url + "/rotate", 409, "ACCESS_REVOKED")
        # The same name does not bring the old jobs back.
        _, _, renamed = await app.create("Haber CMS", ["content_enrich"])
        assert await app.visible(renamed) == set()
        for owner in (second, app.keys["normal"]):
            job = await app.submit(owner)
            await app.delivery(job, "delivered")
            assert await app.visible(owner) >= {job}
        # A review cannot revive work of a revoked record.
        await app.call("POST", f"/v1/admin/jobs/{running}/requeue")
        assert await app.state(running, "failed") == "Job rejected"
    assert running not in app.pipeline.deliveries


async def traces(app, log):
    """No secret in any table or log. No input text in audit records or logs."""
    actions = defaultdict(int)
    for row in await app.db.fetch(
        "SELECT * FROM audit_log WHERE action LIKE 'access.%'"
    ):
        actions[row["action"]] += 1
        assert row["tenant_id"] in ("normal", "fallback") and row["actor"]
        assert json.loads(row["details_json"])["access_id"]
    assert actions["access.create"] == 4 and actions["access.rotate"] == 2
    # Repeated revocations are recorded once.
    assert actions["access.secret_revoke"] == actions["access.revoke"] == 1
    assert actions["access.update"] >= 6
    stored = ""
    for table in (
        "audit_log",
        "app_access",
        "app_access_secrets",
        "jobs",
        "job_deliveries",
    ):
        rows = await app.db.fetch(f"SELECT t::text FROM {table} t")
        text = "".join(row[0] for row in rows)
        assert text, table
        stored += text
        if table == "audit_log":
            assert TEXT not in text
    for redis_key in await app.redis.keys("*"):
        stored += repr(redis_key) + repr(await app.redis.dump(redis_key))
    export = await app.client.get(
        "/v1/admin/audit/export",
        headers={"Authorization": "Bearer " + app.keys["admin"]},
    )
    assert export.status_code == 200 and "access.create" in export.text
    os.lseek(log.fileno(), 0, os.SEEK_SET)
    logs = os.read(log.fileno(), 1 << 24).decode(errors="replace")
    assert "job_failure" in logs and TEXT not in logs
    assert len(app.secrets) >= 6
    for secret in app.secrets:
        for place in (stored, logs, export.text):
            assert (
                secret not in place and secret.removeprefix("babilus_app_") not in place
            )


async def check(service, keys, pipeline, port):
    async with ContractClient(
        base_url=service[1], trust_env=False, timeout=10
    ) as client:
        app = Applications(service, client, keys, pipeline, port)
        await administration(app)
        access, secret_id, secret = await app.create("Haber CMS", ["content_enrich"])
        _, _, second = await app.create("Arşiv", ["content_enrich"])
        _, _, foreign = await app.create("Haber CMS", ["content_enrich"], "fallback")
        await isolation(app, secret, second, foreign)
        await permissions(app, access, secret)
        secret_id, secret = await rotation(app, access, secret_id, secret)
        secret = await leaked_secret(app, access, secret_id, secret)
        await disabled_record(app, access, secret)
        await revoked_record(app, access, secret, second)
        assert not pipeline.errors, pipeline.errors
        return app


async def main():
    # Only the consumers call a worker here, so each installation gets its own.
    pipelines = {role: Pipeline() for role in ROLES}
    servers = {
        role: await asyncio.start_server(pipeline.serve, "127.0.0.1", 0)
        for role, pipeline in pipelines.items()
    }
    ports = {role: s.sockets[0].getsockname()[1] for role, s in servers.items()}
    with captured_stderr() as log:
        async with (
            servers["upgraded"],
            servers["fresh"],
            gateways(ports["fresh"]) as (roles, keys, _),
        ):
            async with asyncio.TaskGroup() as group:
                tasks = [
                    group.create_task(
                        check(roles[role], keys, pipelines[role], ports[role])
                    )
                    for role in ROLES
                ]
            for task in tasks:
                app = task.result()
                async with ContractClient(
                    base_url=app.service[1], trust_env=False
                ) as app.client:
                    await traces(app, log)
    print(
        "Application access: isolation, narrowing, rotation, revocation and traces OK on both databases"
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    asyncio.run(main())
