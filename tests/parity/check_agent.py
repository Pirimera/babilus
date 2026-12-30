"""Read-only agent bounds and side effects on both database histories."""

import asyncio
import json

from tests.contract.client import ContractClient
from tests.e2e.check_app_access import Applications, path
from tests.parity.check_proofread import policy_patch
from tests.parity.check_text import cache_snapshot, patch_policy, wait_for_meter
from tests.parity.check_workflow import (
    BOTH,
    BRIEF,
    CHECK,
    DRAFT,
    SELECTION,
    SOURCES,
    WorkflowWorker,
)
from tests.parity.environment import ROLES, gateways

URL = "/v1/agents/publishing.review/run"
GRANT = "agent.publishing.review@0.1.0"
PERMISSIONS = [GRANT, *BOTH]
REQUEST = {"version": "0.1.0", "locale": "tr", "sources": SOURCES, "max_steps": 2}


async def exercise(service, client, keys, worker):
    _, _, db, redis = service
    app = Applications(service, client, keys, None, None)
    allowed = dict.fromkeys(PERMISSIONS, True)
    worker.draft = SELECTION
    worker.report = {"findings": []}
    await patch_policy(db, "normal", **policy_patch(features=allowed))
    record, _, key = await app.create("Review agent", PERMISSIONS)
    _, _, short = await app.create("Draft only", [GRANT, BRIEF])
    _, _, plain = await app.create("No agent", BOTH)
    _, _, foreign = await app.create("Other workspace", PERMISSIONS, tenant="limited")
    usage = "SELECT coalesce(sum(request_count),0) FROM usage_daily WHERE tenant_id='normal'"
    events = (
        "SELECT actor,tenant_id,details_json FROM audit_log WHERE action='agent.step'"
    )
    seen = []

    async def invoke(
        status=200,
        code=None,
        *,
        token=key,
        body=REQUEST,
        calls=0,
        counted=None,
        attempted=None,
        url=URL,
    ):
        start, meter = len(worker.payloads), await db.fetchval(usage)
        count = len(await db.fetch(events))
        headers = {"Authorization": "Bearer " + token} if token else {}
        res = await client.post(url, headers=headers, json=body)
        assert res.status_code == status, (res.status_code, status)
        result = res.json()
        if code:
            assert result["detail"]["error"]["code"] == code
            assert "brief" not in result and "proofread" not in result
            assert "Sergi" not in res.text
        else:
            assert (
                result["agent_id"] == "publishing.review"
                and result["version"] == "0.1.0"
            )
            assert result["max_steps"] == body["max_steps"]
            assert result["review_status"] == "required"
            assert result["steps_used"] == calls <= body["max_steps"]
        assert not token or token not in res.text
        assert len(worker.payloads) - start == calls and not worker.errors
        assert await db.fetchval(usage) == meter + (
            calls if counted is None else counted
        )
        assert len(await db.fetch(events)) == count + (
            calls if attempted is None else attempted
        )
        seen.append(
            (status, code, calls, result.get("status"), result.get("stop_reason"))
        )
        return result

    await invoke(401, "UNAUTHORIZED", token=None)
    await invoke(401, "UNAUTHORIZED", token=keys["admin"])
    await invoke(403, "APPLICATION_KEY_REQUIRED", token=keys["normal"])
    await invoke(
        403, "TENANT_MISMATCH", token=foreign, body=REQUEST | {"tenant_id": "normal"}
    )
    await invoke(403, "TENANT_MISMATCH", url=URL + "?tenant_id=limited")
    await invoke(403, "FEATURE_DISABLED", token=plain)
    await invoke(404, "CAPABILITY_NOT_FOUND", token=short)
    await invoke(
        422,
        "INVALID_REQUEST",
        body={k: v for k, v in REQUEST.items() if k != "max_steps"},
    )
    for budget in (None, 0, -1, 3, 999, True, "1", 1.5):
        await invoke(422, "INVALID_REQUEST", body=REQUEST | {"max_steps": budget})
    for extra in (
        {"model": "other"},
        {"steps": []},
        {"permissions": PERMISSIONS},
        {"tools": ["publish"]},
        {"callback_url": "https://example.invalid"},
        {"tenant_id": None},
        {"locale": "de"},
        {"version": "1.0.0"},
        {"sources": []},
        {"sources": SOURCES * 2},
    ):
        await invoke(422, "INVALID_REQUEST", body=REQUEST | extra)
    await invoke(422, "INVALID_REQUEST", url=URL + "?max_steps=1")
    for features in (dict.fromkeys(BOTH, True), allowed | {GRANT: False}):
        await patch_policy(db, "normal", features=features)
        await invoke(403, "FEATURE_DISABLED")
    for permission in (*BOTH, "capability.run", "text"):
        await patch_policy(db, "normal", features=allowed | {permission: False})
        await invoke(404, "CAPABILITY_NOT_FOUND")
    assert not await db.fetchval("SELECT count(*) FROM capability_runs")

    # A one-step budget never needs the unreachable proofread grant.
    await patch_policy(db, "normal", features=allowed | {CHECK: False})
    result = await invoke(token=short, body=REQUEST | {"max_steps": 1}, calls=1)
    assert result["status"] == "stopped" and result["stop_reason"] == "STEP_LIMIT"
    assert result["brief"]["output"] == DRAFT and result["proofread"] is None
    await patch_policy(db, "normal", features=allowed)
    one = await invoke(body=REQUEST | {"max_steps": 1}, calls=1)
    assert one["stop_reason"] == "STEP_LIMIT" and one["proofread"] is None

    done = await invoke(body=REQUEST | {"tenant_id": "normal"}, calls=2)
    assert done["status"] == "complete" and done["brief"]["output"] == DRAFT
    assert done["proofread"]["output"]["document_revision"] == done["brief"]["run_id"]
    assert json.loads(worker.payloads[-1]["input"])["document"]["body"] == "\n".join(
        row["claim"] for row in DRAFT["items"]
    )
    steps = {}
    for event in await db.fetch(events):
        details = json.loads(event["details_json"])
        if details["agent_run_id"] == done["run_id"]:
            assert (
                event["actor"] == "application:" + record
                and event["tenant_id"] == "normal"
            )
            assert details["agent_id"] == done["agent_id"] and details["max_steps"] == 2
            steps[details["step"]] = details["run_id"]
    assert steps == {1: done["brief"]["run_id"], 2: done["proofread"]["run_id"]}

    worker.draft = {"decision": "conflict", "selected": [2, 3]}
    assert (await invoke(calls=1))["stop_reason"] == "REVIEW_REQUIRED"
    worker.draft = {"decision": "unsupported", "selected": []}
    assert (await invoke(calls=1, body=REQUEST | {"max_steps": 1}))[
        "stop_reason"
    ] == "INSUFFICIENT_EVIDENCE"
    worker.draft = SELECTION

    # A model cannot add a new action or override a step limit.
    worker.draft = SELECTION | {"tools": ["publish"], "max_steps": 3}
    await invoke(502, "SCHEMA_VALIDATION_FAILED", calls=1, counted=0)
    worker.draft = SELECTION
    worker.report = {"invalid": True}
    partial = await invoke(calls=2)
    assert partial["status"] == "partial"
    assert (
        partial["proofread"]["output"]["checks"]["consistency"]["status"]
        == "invalid_reply"
    )
    worker.report = {"findings": []}

    # A budget of two actions does not override a quota of one remaining request.
    await patch_policy(
        db, "normal", quota={"daily_requests": int(await db.fetchval(usage)) + 1}
    )
    await invoke(429, "QUOTA_EXCEEDED", calls=1, attempted=2)
    await patch_policy(db, "normal", quota={"daily_requests": 100000})
    failures = [
        details
        for row in await db.fetch(events)
        if not (details := json.loads(row["details_json"]))["success"]
    ]
    assert sorted((d["step"], d["code"]) for d in failures) == [
        (1, "SCHEMA_VALIDATION_FAILED"),
        (2, "QUOTA_EXCEEDED"),
    ]

    # Withdraw just the agent permission between steps. Both ordinary tasks remain allowed.
    for change in ("workspace", "application"):
        before, start = await db.fetchval(usage), len(worker.payloads)
        async with db.transaction():
            await db.execute("LOCK TABLE usage_daily IN SHARE MODE")
            task = asyncio.create_task(
                client.post(
                    URL, headers={"Authorization": "Bearer " + key}, json=REQUEST
                )
            )
            await wait_for_meter(db)
            if change == "workspace":
                await patch_policy(db, "normal", features=dict.fromkeys(BOTH, True))
            else:
                await app.call(
                    "PATCH", path("normal", record), json={"permissions": BOTH}
                )
        response = await task
        assert (
            response.status_code == 403
            and response.json()["detail"]["error"]["code"] == "FEATURE_DISABLED"
        )
        assert "Sergi" not in response.text and len(worker.payloads) == start + 1
        assert await db.fetchval(usage) == before + 1
        await patch_policy(db, "normal", features=allowed)
        seen.append((change, response.status_code))
    assert not await db.fetchval("SELECT count(*) FROM jobs")
    assert not await db.fetchval("SELECT count(*) FROM job_deliveries")
    assert not await db.fetchval(
        "SELECT count(*) FROM audit_log WHERE action='workflow.step'"
    )
    assert not await cache_snapshot(redis)
    log = str(await db.fetch(events))
    assert not any(
        value in log for value in ("Sergi", "notice@1", "Sentetik", *app.secrets)
    )
    return seen


async def main():
    worker = WorkflowWorker()
    server = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server, gateways(port, cloud_port=port) as (services, keys, _):
        results = []
        for role in ROLES:
            async with ContractClient(
                base_url=services[role][1], timeout=15, trust_env=False
            ) as client:
                results.append(await exercise(services[role], client, keys, worker))
        assert results[0] == results[1]
    print(
        "Review agent: action limits, grants, live revocation, usage and audit OK on both databases"
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    asyncio.run(main())
