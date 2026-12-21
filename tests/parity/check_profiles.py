"""A local candidate must intersect operator hardware approvals and tenant routing."""

import asyncio

import httpx

from tests.parity.check_summary import GRANT, LOCAL, PATH, TEXT, SummaryWorker
from tests.parity.check_text import patch_policy
from tests.parity.environment import MODEL, ROLES, gateways
from tools.diagnostics.activation import Selection, change

CANDIDATE = "qwen3-32b"
APPROVAL = {"structured_output": True, "tools": [], "tasks": ["text_summarize"]}
BODY = {
    "locale": "tr",
    "sources": [{"ref": "doc@2", "text": TEXT}],
    "version": "1.0.0",
    "input": {},
}


async def main():
    worker = SummaryWorker()
    async with await asyncio.start_server(worker.handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        for approval in (
            APPROVAL,
            APPROVAL | {"structured_output": False},
            APPROVAL | {"tools": ["unexpected"]},
            APPROVAL | {"tasks": ["text_generate"]},
            None,
        ):
            approved = {CANDIDATE: approval} if approval else {}
            async with gateways(port, capability_models=approved) as (roles, keys, _):
                for role in ROLES:
                    _, url, db, _ = roles[role]
                    async with httpx.AsyncClient(
                        base_url=url,
                        headers={"Authorization": "Bearer " + keys["normal"]},
                    ) as client:
                        for model, alternative, allowed in [
                            (CANDIDATE, None, False),
                            (
                                CANDIDATE,
                                {"tier": "local", "model": CANDIDATE},
                                approval == APPROVAL,
                            ),
                            (MODEL, None, True),
                        ]:
                            await patch_policy(
                                db,
                                "normal",
                                features={GRANT: True},
                                models={GRANT: model},
                                task_overrides={
                                    "text_summarize": {
                                        "primary": LOCAL,
                                        "fallback": alternative,
                                        "max_ms": 5000,
                                    }
                                },
                            )
                            worker.model = model
                            before = len(worker.payloads)
                            response = await client.post(PATH, json=BODY)
                            assert response.status_code == (200 if allowed else 503), (
                                role,
                                approval,
                                response.text,
                            )
                            assert (
                                len(worker.payloads) == before + int(allowed)
                                and not worker.errors
                            )
                        if approval == APPROVAL:
                            await switches(client, worker, keys, db)
    print("Two local profiles, 30 authorization and capability checks passed")


async def switches(client, worker, keys, db):
    task = "text.summarize"
    route = {
        "text_summarize": {
            "primary": LOCAL,
            "fallback": {"tier": "local", "model": CANDIDATE},
            "max_ms": 5000,
        }
    }
    for tenant in ("normal", "fallback"):
        await patch_policy(
            db, tenant, models={}, features={GRANT: True}, task_overrides=route
        )
    path = "/v1/admin/tenants/normal/policy"
    async with httpx.AsyncClient(
        base_url=client.base_url, headers={"Authorization": "Bearer " + keys["admin"]}
    ) as admin:
        old = await admin.get(path)
        await change(admin, "normal", task, Selection("1.0.0", CANDIDATE))
        stale = await admin.put(
            path, json=old.json(), headers={"If-Match": old.headers["etag"]}
        )
        assert (
            stale.status_code == 412
            and stale.json()["detail"]["error"]["code"] == "POLICY_REVISION_CONFLICT"
        )
        worker.model = CANDIDATE
        assert (await client.post(PATH, json=BODY)).status_code == 200
        worker.model = MODEL
        assert (
            await client.post(
                PATH, json=BODY, headers={"Authorization": "Bearer " + keys["fallback"]}
            )
        ).status_code == 200
        await change(admin, "normal", task, None, rollback=True)
        assert (await client.post(PATH, json=BODY)).status_code == 200
        await patch_policy(db, "normal", features={GRANT: True, "text": False})
        await change(admin, "normal", task, None, rollback=True)
        assert (await client.post(PATH, json=BODY)).status_code == 404
        await patch_policy(db, "normal", features={GRANT: True})
        await change(admin, "normal", task, None)
        assert (await client.post(PATH, json=BODY)).status_code == 404
        assert (await client.get("/v1/capabilities")).json()["capabilities"] == []
        assert not worker.errors
        # The two evidence tasks share text_generate. Switching one must not affect the other.
        grants = {
            f"capability.{name}@0.1.0": True
            for name in ("publishing.brief", "legal.clauses")
        }
        await patch_policy(db, "normal", features=grants)
        await change(admin, "normal", "legal.clauses", Selection("0.1.0", CANDIDATE))
        await change(admin, "normal", "legal.clauses", None, rollback=True)
        assert (
            "capability.legal.clauses@0.1.0"
            not in (await admin.get(path)).json()["models"]
        )
        await change(admin, "normal", "legal.clauses", None)
        catalog = (await client.get("/v1/capabilities")).json()["capabilities"]
        assert [item["capability_id"] for item in catalog] == ["publishing.brief"]


if __name__ == "__main__":
    asyncio.run(main())
