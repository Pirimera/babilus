"""Queued jobs keep the glossary version they were accepted with, in both database setups."""

import asyncio
import json
from tempfile import TemporaryFile

from tests.contract.client import ContractClient
from tests.e2e.check_consumer import Pipeline
from tests.e2e.check_job_diagnostics import RECEIVER, SUBMIT, terminal
from tests.e2e.check_proofread_jobs import TARGET
from tests.parity.check_glossary import (
    CASES,
    NAME,
    VERSION,
    Glossaries,
    access,
    reply,
)
from tests.parity.check_proofread import ProofreadWorker
from tests.parity.check_text import patch_policy
from tests.parity.compare_jobs import STAGES
from tests.parity.consumer import consume
from tests.parity.environment import gateways


async def check(service, client, keys, worker, receiver, ports, log):
    _, _, db, _ = service
    admin = Glossaries(client, keys)
    headers = {"Authorization": "Bearer " + keys["normal"]}
    case = CASES[0]
    body = {
        "tenant_id": "normal",
        "job_type": "capability.run",
        "callback_url": RECEIVER,
        "callback_secret": receiver.secret,
        "input_urls": [],
        "options": {
            "capability_id": NAME,
            "run": {"version": VERSION, "locale": "tr", "input": case["input"]},
        },
    }

    async def submit(status, code=None, **changes):
        response = await client.post(SUBMIT, json=body | changes, headers=headers)
        assert response.status_code == status, (response.status_code, response.text)
        value = response.json()
        assert value.get("detail", {}).get("error", {}).get("code") == code
        return value.get("job_id")

    async def finished(job):
        view = await terminal(client, headers, job)
        assert view["status"] == "completed", view
        result = view["result"]["capability"]
        assert json.loads(receiver.deliveries[job][0])["capability"] == result
        return result["output"], result["decision"]["code"]

    await patch_policy(db, "normal", **access(features={TARGET: True}))
    worker.raw = json.dumps(reply(case["expected"]), ensure_ascii=False)

    without = await submit(202)
    await admin.select(None, required=True)
    await submit(409, "GLOSSARY_REQUIRED")
    assert await db.fetchval("SELECT count(*) FROM jobs") == 1

    await admin.ready(5)
    await admin.select("yayin-tr@4", required=True)
    old = await submit(202, idempotency_key="old")
    await admin.select("yayin-tr@5", required=True)
    new = await submit(202, idempotency_key="new")
    # A repeated request returns the same job with its first version.
    assert await submit(202, idempotency_key="old") == old
    pins = await db.fetch("SELECT job_id, version FROM job_glossaries")
    assert {row["job_id"]: row["version"] for row in pins} == {old: 4, new: 5}

    async with consume(
        service, keys, *ports, attempts=2, cloud_port=ports[0], stderr=log
    ):
        output, code = await finished(old)
        assert (output, code) == (case["expected"], "FINDINGS_REPORTED")
        output, _ = await finished(new)
        assert output["glossary"] == "yayin-tr@5"
        # The requirement came after this job, which has no version to run with.
        view = await terminal(client, headers, without)
        assert (view["status"], view["error"]) == ("failed", "GLOSSARY_REQUIRED"), view
        assert len(worker.payloads) == 2

        # A failed engine uses every attempt first. An unusable reply is final.
        for mode, raw, status, calls in (
            ("fail", '{"findings":[]}', "failed", 2),
            ("ok", '{"document":"x"}', "invalid_reply", 1),
        ):
            before = len(worker.payloads)
            worker.mode, worker.raw = mode, raw
            output, code = await finished(await submit(202))
            assert code == "PARTIAL_RESULT" and output["status"] == "partial"
            assert output["checks"]["consistency"] == {"status": status, "fields": []}
            assert [f["source"] for f in output["findings"]] == ["yayin-tr@5/T01"]
            assert len(worker.payloads) == before + calls
    assert (
        await db.fetchval("SELECT coalesce(sum(request_count),0) FROM job_usage_events")
        == 4
    )
    for payload in worker.payloads:
        assert "yayin-tr" not in json.dumps(payload, ensure_ascii=False)
    assert not worker.errors and not receiver.errors


async def stage_check(stage):
    worker, receiver = ProofreadWorker(), Pipeline()
    model = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
    sink = await asyncio.start_server(receiver.serve, "127.0.0.1", 0)
    ports = [server.sockets[0].getsockname()[1] for server in (model, sink)]
    async with model, sink, gateways(ports[0], cloud_port=ports[0]) as (roles, keys, _):
        service = roles[stage]
        with TemporaryFile() as log:
            async with ContractClient(base_url=service[1], trust_env=False) as client:
                await check(service, client, keys, worker, receiver, ports, log)
    print(stage, "queued glossary versions, requirement and partial results passed")


async def main():
    for stage in STAGES:
        await stage_check(stage)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    asyncio.run(main())
