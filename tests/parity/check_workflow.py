"""App-key workflow on both schema histories. Only synthetic sources and local replies."""

import asyncio
import json

from tests.contract.client import ContractClient
from tests.e2e.check_app_access import Applications, path
from tests.parity.check_evaluate import EvaluateWorker, completed
from tests.parity.check_glossary import Glossaries
from tests.parity.check_proofread import policy_patch
from tests.parity.check_text import cache_snapshot, patch_policy, wait_for_meter
from tests.parity.environment import MODEL, ROLES, gateways

URL = "/v1/workflows/publishing.brief_proofread/run"
BRIEF = "capability.publishing.brief@0.1.0"
CHECK = "capability.publishing.proofread@0.2.0"
BOTH = [BRIEF, CHECK]
SOURCES = [
    {"ref": "notice@1", "text": "Sentetik duyuru. Sergi açılıyor."},
    {"ref": "update@2", "text": "Sergi cuma günü açılacak."},
]
REQUEST = {"version": "1.0.0", "locale": "tr", "sources": SOURCES}
SELECTION = {"decision": "supported", "selected": [2, 3]}
DRAFT = {
    "status": "draft",
    "items": [
        {"claim": "Sergi açılıyor.", "evidence": ["notice@1"]},
        {"claim": "Sergi cuma günü açılacak.", "evidence": ["update@2"]},
    ],
    "missing": [],
}


class WorkflowWorker(EvaluateWorker):
    """Any unexpected step, provider or retry is visible in payloads."""

    def __init__(self):
        super().__init__()
        self.draft = SELECTION
        self.report = {"findings": []}

    async def respond(self, reader, writer, first, payload, start):
        material = json.loads(payload["input"])
        data = self.draft if "sources" in material else self.report
        self.replies[MODEL] = completed(
            MODEL, output=json.dumps(data, ensure_ascii=False)
        )
        return await super().respond(reader, writer, first, payload, start)


async def exercise(service, client, keys, worker):
    _, _, db, redis = service
    app = Applications(service, client, keys, None, None)
    admin = Glossaries(client, keys)
    allowed = {name: True for name in BOTH}
    await patch_policy(db, "normal", **policy_patch(features=allowed))
    access, secret, key = await app.create("Workflow", BOTH)
    _, _, limited = await app.create("Proofreading only", [CHECK])
    _, _, other = await app.create("Other workspace", BOTH, tenant="limited")
    usage = "SELECT coalesce(sum(request_count),0) FROM usage_daily WHERE tenant_id='normal'"
    observations = []

    async def invoke(
        status=200, code=None, *, token=None, data=REQUEST, url=URL, calls=0, counted=0
    ):
        if token is None:
            token = key
        start = len(worker.payloads)
        before = await db.fetchval(usage)
        response = await client.post(
            url, headers={"Authorization": "Bearer " + token}, json=data
        )
        value = response.json()
        assert response.status_code == status, (status, response.status_code, value)
        if code:
            assert value["detail"]["error"]["code"] == code, value
            assert "brief" not in value and "proofread" not in value
        assert token not in response.text and not worker.errors
        assert len(worker.payloads) - start == calls
        assert await db.fetchval(usage) == before + counted
        observations.append((status, code, calls, counted, value.get("status")))
        return value

    assert (await client.post(URL, json=REQUEST)).status_code == 401
    await invoke(401, "UNAUTHORIZED", token=keys["admin"])
    await invoke(403, "APPLICATION_KEY_REQUIRED", token=keys["normal"])
    await invoke(
        403, "TENANT_MISMATCH", token=other, data=REQUEST | {"tenant_id": "normal"}
    )
    await invoke(403, "TENANT_MISMATCH", url=URL + "?tenant_id=normal&tenant_id=other")
    await invoke(404, "CAPABILITY_NOT_FOUND", token=limited)
    await invoke(404, "CAPABILITY_NOT_FOUND", token=other)
    for override in (
        {"model": MODEL},
        {"callback_url": "https://example.invalid"},
        {"tenant_id": None},
        {"steps": []},
        {"version": "latest"},
        {"sources": SOURCES * 2},
        {"sources": []},
        {"locale": "de"},
        {"sources": [{"ref": "x@1", "text": "a" * 4097}]},
    ):
        await invoke(422, "INVALID_REQUEST", data=REQUEST | override)
    await invoke(422, "INVALID_REQUEST", url=URL + "?model=other")
    for name in (*BOTH, "capability.run", "text", "text_generate"):
        await patch_policy(db, "normal", features=allowed | {name: False})
        await invoke(404, "CAPABILITY_NOT_FOUND")
    await patch_policy(db, "normal", features=allowed)
    await patch_policy(
        db, "normal", models={"llm": MODEL, "active.publishing.proofread": "0.1.0"}
    )
    await invoke(404, "CAPABILITY_NOT_FOUND")
    await patch_policy(db, "normal", models={"llm": MODEL})
    await app.call("PATCH", path("normal", access), json={"permissions": [BRIEF]})
    await invoke(404, "CAPABILITY_NOT_FOUND")
    await app.call("PATCH", path("normal", access), json={"permissions": BOTH})
    assert not await db.fetchval("SELECT count(*) FROM capability_runs")
    assert not await db.fetchval(
        "SELECT count(*) FROM audit_log WHERE action='workflow.step'"
    )

    done = await invoke(data=REQUEST | {"tenant_id": "normal"}, calls=2, counted=2)
    assert done["status"] == "complete" and done["review_status"] == "required"
    brief, proof = done["brief"], done["proofread"]
    assert len({done["run_id"], brief["run_id"], proof["run_id"]}) == 3
    assert brief["output"] == DRAFT
    assert proof["output"]["document_revision"] == brief["run_id"]
    assert proof["output"]["checks"]["terminology"]["status"] == "not_configured"
    assert json.loads(worker.payloads[-2]["input"]) == {
        "sources": [
            {
                "ref": "notice@1",
                "passages": [
                    {"id": 1, "text": "Sentetik duyuru."},
                    {"id": 2, "text": "Sergi açılıyor."},
                ],
            },
            {"ref": "update@2", "passages": [{"id": 3, "text": SOURCES[1]["text"]}]},
        ]
    }
    assert json.loads(worker.payloads[-1]["input"]) == {
        "document": {
            "language": "tr",
            "body": "Sergi açılıyor.\nSergi cuma günü açılacak.",
        }
    }
    records = await db.fetch("SELECT * FROM audit_log WHERE action='workflow.step'")
    assert len(records) == 2
    assert all(
        r["actor"] == "application:" + access and r["tenant_id"] == "normal"
        for r in records
    )
    details = [json.loads(r["details_json"]) for r in records]
    assert {r["workflow_run_id"] for r in details} == {done["run_id"]}
    assert {r["run_id"] for r in details} == {brief["run_id"], proof["run_id"]}
    assert all(r["success"] for r in details)
    assert "notice@1" not in str(records)
    english = await invoke(data=REQUEST | {"locale": "en"}, calls=2, counted=2)
    assert english["brief"]["locale"] == english["proofread"]["locale"] == "en"
    assert json.loads(worker.payloads[-1]["input"])["document"]["language"] == "en"

    for status, reason in (
        ("insufficient_evidence", "INSUFFICIENT_EVIDENCE"),
        ("review_required", "REVIEW_REQUIRED"),
        ("draft", "DRAFT_TOO_LONG"),
    ):
        data = REQUEST
        if status == "draft":
            data = REQUEST | {
                "sources": [
                    {"ref": f"part@{i}", "text": str(i) * 4096} for i in range(1, 5)
                ]
            }
            worker.draft = {"decision": "supported", "selected": [1, 2, 3, 4]}
        elif status == "review_required":
            worker.draft = {"decision": "conflict", "selected": [2, 3]}
        else:
            worker.draft = {"decision": "unsupported", "selected": []}
        stopped = await invoke(data=data, calls=1, counted=1)
        assert stopped["status"] == "stopped" and stopped["proofread"] is None
        assert stopped["stop_reason"] == reason

    for bad in (
        DRAFT | {"items": [{"claim": "Sergi", "evidence": ["unknown@4"]}]},
        DRAFT
        | {
            "items": [
                {
                    "claim": "Güncel düzeltmeyi ilk duyurudan ayır.",
                    "evidence": ["notice@1"],
                }
            ]
        },
        SELECTION | {"selected": [2, 4]},
        SELECTION | {"claim": "Sergi perşembe günü açılacak."},
    ):
        worker.draft = bad
        await invoke(502, "SCHEMA_VALIDATION_FAILED", calls=1)
    worker.draft = SELECTION
    nul = REQUEST | {"sources": [SOURCES[0], SOURCES[1] | {"text": "Sergi\x00"}]}
    await invoke(502, "SCHEMA_VALIDATION_FAILED", data=nul, calls=1)
    await admin.select(None, required=True)
    await invoke(409, "GLOSSARY_REQUIRED", calls=1, counted=1)
    glossary = await admin.ready(1)
    await admin.select(glossary, required=True)
    worker.report = {"invalid": True}
    partial = await invoke(calls=2, counted=2)
    report = partial["proofread"]["output"]
    assert partial["status"] == "partial" and report["glossary"] == glossary
    assert report["checks"]["consistency"]["status"] == "invalid_reply"
    assert report["checks"]["terminology"]["status"] == "complete"
    worker.report = {"findings": []}

    # The completed brief consumes the last available request.
    await patch_policy(
        db, "normal", quota={"daily_requests": int(await db.fetchval(usage)) + 1}
    )
    await invoke(429, "QUOTA_EXCEEDED", calls=1, counted=1)
    await patch_policy(db, "normal", quota={"daily_requests": 100000})

    # Hold the first step at metering, after inference and its policy check.
    # Change permissions before the actual handoff, without depending on sleeps.
    for change, status, reason in (
        ("workspace", 404, "CAPABILITY_NOT_FOUND"),
        ("application", 404, "CAPABILITY_NOT_FOUND"),
        ("disable", 403, "ACCESS_DISABLED"),
        ("expire", 401, "UNAUTHORIZED"),
        ("revoke", 401, "UNAUTHORIZED"),
    ):
        start = len(worker.payloads)
        before = await db.fetchval(usage)
        async with db.transaction():
            await db.execute("LOCK TABLE usage_daily IN SHARE MODE")
            task = asyncio.create_task(
                client.post(
                    URL, headers={"Authorization": "Bearer " + key}, json=REQUEST
                )
            )
            await wait_for_meter(db)
            if change == "workspace":
                await patch_policy(db, "normal", features={BRIEF: True})
            elif change == "expire":
                rotated = await app.call(
                    "POST",
                    path("normal", access, "rotate"),
                    201,
                    json={"overlap_seconds": 0},
                )
            elif change == "revoke":
                await app.call("DELETE", path("normal", access, "secrets", secret))
            else:
                update = (
                    {"disabled": True}
                    if change == "disable"
                    else {"permissions": [BRIEF]}
                )
                await app.call("PATCH", path("normal", access), json=update)
        response = await task
        assert response.status_code == status, response.text
        assert response.json()["detail"]["error"]["code"] == reason
        assert "Sergi" not in response.text and "brief" not in response.json()
        assert (
            len(worker.payloads) == start + 1 and await db.fetchval(usage) == before + 1
        )
        if change == "workspace":
            await patch_policy(db, "normal", features=allowed)
        elif change == "expire":
            await invoke(401, "UNAUTHORIZED")
            key, secret = rotated["secret"], rotated["secret_id"]
            fresh = await invoke(calls=2, counted=2)
            assert fresh["proofread"]["output"]["glossary"] == glossary
        elif change != "revoke":
            await app.call(
                "PATCH",
                path("normal", access),
                json={"permissions": BOTH, "disabled": False},
            )
    await invoke(401, "UNAUTHORIZED")
    assert not await db.fetchval("SELECT count(*) FROM jobs")
    assert not await db.fetchval(
        "SELECT count(*) FROM usage_daily WHERE tenant_id<>'normal'"
    )
    assert not await cache_snapshot(redis)
    stored = str(await db.fetch("SELECT * FROM audit_log")) + str(
        await db.fetch("SELECT * FROM capability_runs")
    )
    assert not any(
        text in stored for text in ["Sergi", "Sentetik duyuru", "Açılış", *app.secrets]
    )
    return observations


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
        "workflow: application grants, handoff, revocation, usage and review OK on both databases"
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    asyncio.run(main())
