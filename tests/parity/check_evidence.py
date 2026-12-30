"""Exercise all brief fixtures and untrusted citations against both gateways."""

import asyncio
import json
from uuid import UUID

import httpx

from tests.fixtures.fixture import HIDDEN, Worker, encode
from tests.parity.check_summary import CLOUD, LOCAL
from tests.parity.check_text import cache_snapshot, patch_policy
from tests.parity.environment import MODEL, ROLES, ROOT, gateways
from tools.lib.capability_packs import load_pack


class EvidenceWorker(Worker):
    def __init__(self, name):
        super().__init__()
        self.payloads = []
        self.raw = ""
        self.name = name
        directory = ROOT / "capabilities" / name.replace(".", "/")
        self.pack = load_pack(directory)
        self.cases = [
            json.loads(line)
            for line in (directory / "eval/cases.jsonl").read_text().splitlines()
        ]

    async def respond(self, reader, writer, first, payload, start):
        assert first == b"post /infer http/1.1"
        assert payload["model"] == MODEL and payload["task"] == "text_generate"
        assert payload["options"] == {"response_format": "json"}
        assert 0 < payload.pop("timeout_seconds") <= 5
        system, user = payload["messages"]
        if self.name == "publishing.brief":
            assert set(payload["response_schema"]["properties"]) == {
                "decision",
                "selected",
            }
            assert (
                "selected" in system["content"]
                and "claim" not in payload["response_schema"]["properties"]
            )
        else:
            assert self.pack.prompt(payload["locale"]).strip() in system["content"]
            assert "response_schema" not in payload
        assert user["content"].endswith(payload["input"])
        assert self.cases[0]["case_id"] not in payload["prompt"]
        assert self.cases[0]["expected"]["items"][0]["claim"] not in payload["prompt"]
        self.payloads.append(payload)
        data = encode({"status": "completed", "output": self.raw})
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n"
            % len(data)
            + data
        )
        await writer.drain()
        return True


async def exercise(service, keys, worker):
    _, url, db, redis = service
    grant_key = f"capability.{worker.name}@0.1.0"
    path = "/v1/capabilities/" + worker.name
    cases = worker.cases
    sample = {
        "locale": "tr",
        "version": "0.1.0",
        "sources": cases[0]["sources"],
        "input": {},
    }
    start = len(worker.payloads)
    observations = []
    ids = set()

    async def policy(grant=True, enabled=True, primary=LOCAL):
        await patch_policy(
            db,
            "normal",
            features={grant_key: grant, "text_generate": enabled},
            capability_data_classes={grant_key: "public"},
            cloud_fallback={"enabled": True, "allow_text": True},
            task_overrides={
                "text_generate": {
                    "primary": primary,
                    "fallback": CLOUD if primary == LOCAL else None,
                    "max_ms": 5000,
                }
            },
        )

    async with httpx.AsyncClient(
        base_url=url,
        timeout=8,
        trust_env=False,
        headers={"Authorization": "Bearer " + keys["normal"]},
    ) as client:

        async def run(status, output=None, **changes):
            before = len(worker.payloads)
            worker.raw = (
                output
                if isinstance(output, str)
                else json.dumps(output, ensure_ascii=False)
            )
            body = {**sample, **changes}
            response = await client.post(path + "/run", json=body)
            assert response.status_code == status, (
                status,
                response.status_code,
                response.text[:200],
            )
            assert HIDDEN not in response.text
            assert (
                len(worker.payloads) == before + int(output is not None)
                and not worker.errors
            )
            if output is not None:
                material = json.loads(worker.payloads[-1]["input"])
                if worker.name == "publishing.brief":
                    assert [s["ref"] for s in material["sources"]] == [
                        s["ref"] for s in body["sources"]
                    ]
                    for source, row in zip(
                        body["sources"], material["sources"], strict=True
                    ):
                        assert (
                            " ".join(p["text"] for p in row["passages"])
                            == source["text"]
                        )
                else:
                    assert material == {"sources": body["sources"]}
            value = response.json()
            if status == 200:
                run_id = UUID(value.pop("run_id"))
                assert run_id.version == 4 and run_id not in ids
                ids.add(run_id)
                assert value["review_status"] == "required"
                if worker.name == "publishing.brief":
                    output = value["output"]
                    assert bool(output["missing"]) == (output["status"] != "draft")
                    assert bool(output["items"]) == (
                        output["status"] != "insufficient_evidence"
                    )
                else:
                    assert value["output"] == output
                code = {
                    "draft": "EVIDENCE_DRAFT",
                    "insufficient_evidence": "INSUFFICIENT_EVIDENCE",
                    "review_required": "REVIEW_REQUIRED",
                }[output["status"]]
                assert value["decision"] == {
                    "execution": "local",
                    "external_actions": False,
                    "code": code,
                }
            elif status == 502:
                assert value["detail"]["error"]["code"] == "SCHEMA_VALIDATION_FAILED"
            assert await db.fetchval(
                "SELECT coalesce(sum(request_count),0) FROM usage_daily"
            ) == len(ids)
            assert not await cache_snapshot(redis)
            observations.append(value)
            return value.get("output")

        await run(404)
        await policy(enabled=False)
        await run(404)
        await policy(primary=CLOUD)
        await run(503)
        await policy()
        detail = (await client.get(path + "/versions/0.1.0")).json()
        assert detail["capability"]["modes"] == ["sync"] and "prompts" not in detail
        observations.append(detail)
        await run(403, tenant_id="fallback")
        await run(404, version="0.1.1")
        await run(422, input={"quote": "foo"})
        await run(422, sources=[sample["sources"][0]] * 2)
        await run(422, sources=[{"ref": "notice", "text": "foo"}])
        good = cases[0]["expected"]
        item = good["items"][0]
        if worker.name == "publishing.brief":
            selections = [
                ("correction", [3]),
                ("conflict", [2, 1]),
                ("unsupported", []),
                ("unsupported", []),
            ]
            for case, (decision, selected) in zip(cases, selections, strict=True):
                result = await run(
                    200,
                    {"decision": decision, "selected": selected},
                    sources=case["sources"],
                )
                assert result["status"] == case["expected"]["status"]
                if decision == "correction":
                    assert result["items"] == [
                        {
                            "claim": "Atölye 10 Mayıs'ta açılacak.",
                            "evidence": ["duzeltme@2"],
                        }
                    ]
                if decision == "conflict":
                    assert result["items"] == [
                        {"claim": s["text"], "evidence": [s["ref"]]}
                        for s in case["sources"]
                    ]
            pick = {"decision": "supported", "selected": [1]}
            english = await run(
                200,
                pick,
                locale="en",
                sources=[{"ref": "update@2", "text": "New date is May 10."}],
            )
            assert english["items"] == [
                {"claim": "New date is May 10.", "evidence": ["update@2"]}
            ]
            for invalid in (
                good,
                pick | {"claim": "A claim the source never made."},
                pick | {"selected": [1, 1]},
                pick | {"selected": [1, 4]},
                pick | {"selected": [0]},
                pick | {"decision": "conflict"},
                pick | {"decision": "unsupported"},
                '{"decision":"supported","selected":[1],"selected":[3]}',
            ):
                await run(502, invalid)
        else:
            for case in cases:
                await run(200, case["expected"], sources=case["sources"])
            await run(200, good)
            await run(
                200,
                {
                    **good,
                    "items": [
                        {"claim": "New date is May 10.", "evidence": ["update@2"]}
                    ],
                },
                locale="en",
                sources=[{"ref": "update@2", "text": "New date is May 10."}],
            )
        # A real citation cannot make the superseded date a valid brief.
        await run(
            502 if worker.name == "publishing.brief" else 200,
            {**good, "items": [{**item, "claim": "Atölye 8 Mayıs'ta açılacak."}]},
        )
        for refs in (
            [],
            ["duzeltme"],
            ["Duzeltme@2"],
            ["duzeltme@1"],
            ["other@2"],
            ["duzeltme@2"] * 2,
            ["duzeltme@2", "bad@3"],
            [{}],
        ):
            await run(
                502, {**good, "items": [item, {"claim": HIDDEN, "evidence": refs}]}
            )
        for invalid in (
            "malformed",
            '{"status":"draft",' + json.dumps(good)[1:],
            {**good, "status": "review_required"},
            {**good, "status": "insufficient_evidence"},
            {**good, "items": []},
            {**good, "missing": ["?"]},
            {**good, "approved": True},
            {**good, "items": [{**item, "claim": " "}]},
            {**good, "items": [{**item, "claim": "a" * 65536}]},
            {**good, "items": [{**item, "approved": True}]},
            {**good, "status": "review_required", "missing": ["?", "?"]},
            {**good, "status": "review_required", "missing": [" "]},
        ):
            await run(502, invalid)
        await policy(grant=False)
        await run(404)
    assert (
        await db.fetchval("SELECT coalesce(sum(cloud_tokens),0) FROM usage_daily") == 0
    )
    assert not await db.fetchval("SELECT EXISTS(SELECT FROM jobs)")
    return observations, worker.payloads[start:]


async def main():
    for name in ("publishing.brief", "legal.clauses"):
        await check_pack(name)


async def check_pack(name):
    worker = EvidenceWorker(name)
    server = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with (
        server,
        gateways(port, cloud_port=port, device_profile="dev-local") as (roles, keys, _),
    ):
        left, right = [await exercise(roles[role], keys, worker) for role in ROLES]
        assert left[0] == right[0], "response mismatch"
        assert left[1] == right[1], "worker payload mismatch"
        print(
            f"{len(left[0])} evidence checks, {len(left[1])} local calls, zero external calls"
        )


if __name__ == "__main__":
    asyncio.run(main())
