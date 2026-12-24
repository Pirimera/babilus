"""Preview and run one pinned local model for an administrator, with synthetic replies.

Fixed replies prove which model received the text and how its answer is attributed.
They do not measure a model. check_console.py refuses each role on both operations."""

import asyncio
import json

from tests.contract.client import ContractClient
from tests.fixtures.engines import answer, synthetic_engines
from tests.fixtures.fixture import HIDDEN, Worker, encode
from tests.parity.check_proofread import CASES, reply
from tests.parity.check_text import cache_snapshot
from tests.parity.environment import MODEL, ROLES, gateways

SECOND = "qwen3-32b"
TAGS = {MODEL: "qwen3:30b-a3b", SECOND: "qwen3:32b"}
BASE = "/v1/admin/playground/capabilities/publishing.proofread"
APPROVED = {"structured_output": True, "tools": [], "tasks": ["text_generate"]}
LISTED = {
    SECOND: APPROVED,
    "turkish-gemma-9b-t1": {**APPROVED, "tasks": ["text_summarize"]},
    "qwen3-vl-8b": APPROVED,
    "unknown-model": {**APPROVED, "structured_output": False},
    "tool-model": {**APPROVED, "tools": ["search"]},
}
REASONS = {
    MODEL: "ALLOWED",
    SECOND: "ALLOWED",
    "turkish-gemma-9b-t1": "TASK_NOT_APPROVED",
    "qwen3-vl-8b": "NOT_REGISTERED",
    "unknown-model": "STRUCTURED_OUTPUT_REQUIRED",
    "tool-model": "TOOLS_NOT_ALLOWED",
}
# Emoji, a joined emoji sequence and Turkish letters come before the marked text.
CASE = CASES[2]


class EvaluateWorker(Worker):
    """Also stands in for the cloud route, where any request is an error."""

    def __init__(self):
        super().__init__()
        self.payloads = []
        self.replies = {}

    async def respond(self, reader, writer, first, payload, start):
        assert first == b"post /infer http/1.1"
        self.payloads.append(payload)
        data = self.replies[payload["model"]]
        if data is None:
            await asyncio.wait_for(reader.read(1), 50)
            return False
        data = encode(data)
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n"
            % len(data)
            + data
        )
        await writer.drain()
        return True


def completed(model, report=None, **changes):
    output = json.dumps(reply(report or CASE["expected"]), ensure_ascii=False)
    return {
        "status": "completed",
        "output": output,
        "model": model,
        "engine": "ollama",
        "engine_model": TAGS[model],
    } | changes


def body(target, document=CASE["input"], **changes):
    run = {"version": "0.1.0", "locale": "tr", "input": document, **changes}
    return {"model": target, "run": run}


async def untouched(db, redis):
    """Nothing that belongs to a tenant or to live routing may change."""
    assert not await db.fetchval("SELECT count(*) FROM capability_runs")
    assert not await db.fetchval("SELECT count(*) FROM jobs")
    # Only a stored comparison writes results. A single text never does.
    assert not await db.fetchval("SELECT count(*) FROM evaluation_sets")
    assert not await db.fetchval("SELECT count(*) FROM evaluation_trials")
    assert not await cache_snapshot(redis)
    assert not await redis.keys("provider_circuit:*")
    return await db.fetch("SELECT * FROM tenant_policies ORDER BY tenant_id")


async def exercise(service, keys, worker):
    _, url, db, redis = service
    admin = {"Authorization": "Bearer " + keys["admin"]}
    before = await untouched(db, redis)
    async with ContractClient(
        base_url=url, timeout=60, trust_env=False, headers=admin
    ) as client:

        async def run(payload, status, code=None, calls=1):
            start = len(worker.payloads)
            response = await client.post(BASE + "/run", json=payload)
            value = response.json()
            found = value.get("detail", {}).get("error", {}).get("code")
            assert (response.status_code, found) == (status, code), response.text[:300]
            assert HIDDEN not in response.text and not worker.errors
            sent = worker.payloads[start:]
            assert len(sent) == calls, "unexpected model calls"
            return value, sent

        async def audits():
            return await db.fetch(
                "SELECT * FROM audit_log WHERE action='playground.invoke'"
            )

        # A preview reaches no model and records no request.
        start = len(worker.payloads)
        preview = (await client.get(BASE + "/versions/0.1.0")).json()
        assert {t["model"]: t["reason"] for t in preview["targets"]} == REASONS
        for target in preview["targets"]:
            assert target["allowed"] == (target["reason"] == "ALLOWED")
            assert target["default"] == (target["model"] == MODEL)
        assert preview["targets"][0]["model"] == MODEL
        assert (preview["execution"], preview["external_allowed"]) == ("local", False)
        assert preview["limitations"]
        for path in ("/versions/0.1.1", "/versions/latest"):
            assert (await client.get(BASE + path)).status_code == 404
        assert len(worker.payloads) == start and not await audits()
        assert not await db.fetchval("SELECT count(*) FROM usage_daily")

        # A refused target or request sends nothing.
        for model in [m for m, reason in REASONS.items() if reason != "ALLOWED"]:
            await run(body(model), 403, "TARGET_NOT_ALLOWED", calls=0)
        for model in ("", "missing", TAGS[SECOND], "gpt-4.1"):
            await run(body(model), 403, "TARGET_NOT_ALLOWED", calls=0)
        good = body(SECOND)
        for bad in (
            {},
            {"model": SECOND},
            good["run"],
            good | {"fallback": MODEL},
            good | {"provider": "openai"},
            body(SECOND, tenant_id="normal"),
            body(SECOND, model=SECOND),
            body(SECOND, sources=[{"ref": "a@1", "text": "a"}]),
            body(SECOND, {**CASE["input"], "body": " "}),
            body(SECOND, {}),
        ):
            await run(bad, 422, "INVALID_REQUEST", calls=0)
        await run(body(SECOND, version="0.1.1"), 404, "CAPABILITY_NOT_FOUND", calls=0)
        assert not await audits()

        # Each run reaches its own model with the same text and keeps its own answer.
        clean = CASES[1]["expected"] | {
            "document_revision": CASE["input"]["document_revision"]
        }
        worker.replies = {MODEL: completed(MODEL), SECOND: completed(SECOND, clean)}
        inputs = []
        for model, count in ((MODEL, 1), (SECOND, 0), (SECOND, 0)):
            value, (sent,) = await run(body(model), 200)
            assert value["model"] == sent["model"] == model
            assert sent["ollama_model"] == TAGS[model]
            assert isinstance(value["duration_ms"], int)
            findings = value["result"]["output"]["findings"]
            assert len(findings) == count
            for finding in findings:
                for span in finding["spans"]:
                    source = CASE["input"][span["field"]]
                    assert source[span["start"] : span["end"]] == span["text"]
            inputs.append((sent["input"], sent["messages"], sent["response_schema"]))
        # The repeated run was a new model call, so no cached answer was used.
        assert inputs[0] == inputs[1] == inputs[2]

        # Another model's answer never counts for the pinned one.
        for changes in (
            {"engine_model": TAGS[MODEL]},
            {"engine_model": None},
            {"engine": "vllm"},
            {"engine": None},
        ):
            worker.replies[SECOND] = completed(SECOND, **changes)
            await run(body(SECOND), 502, "MODEL_MISMATCH")
        worker.replies[SECOND] = completed(SECOND)
        del worker.replies[SECOND]["engine_model"]
        await run(body(SECOND), 502, "MODEL_MISMATCH")

        # More failures than the circuit allows. The other model still answers.
        worker.replies[SECOND] = {"status": "failed", "error": HIDDEN}
        for _ in range(6):
            await run(body(SECOND), 502, "INFERENCE_FAILED")
        await run(body(MODEL), 200)
        worker.replies[SECOND] = completed(SECOND, output=HIDDEN)
        await run(body(SECOND), 502, "SCHEMA_VALIDATION_FAILED")
        assert await untouched(db, redis) == before

        # A circuit that live traffic opened is respected and stays as it was.
        circuit = f"provider_circuit:open_until:local:{SECOND}"
        await redis.set(circuit, 9999999999)
        await run(body(SECOND), 503, "MODEL_UNAVAILABLE", calls=0)
        assert await redis.get(circuit) == b"9999999999"
        await redis.delete(circuit)

        await redis.set("platform:maintenance_mode", "true")
        await run(body(MODEL), 503, "MAINTENANCE_MODE", calls=0)
        await redis.delete("platform:maintenance_mode")

        records = await audits()
        assert {r["tenant_id"] for r in records} == {"__platform_playground__"}
        assert {json.loads(r["details_json"])["model"] for r in records} == set(TAGS)
        stored = str(records) + str(await db.fetch("SELECT * FROM usage_daily"))
        assert "stant" not in stored and "taslak" not in stored
        assert (
            await db.fetchval(
                "SELECT request_count FROM usage_daily WHERE tenant_id='__platform_playground__'"
            )
            == 4
        )

        # An application cannot choose a model, with its own key or in the request.
        start = len(worker.payloads)
        tenant = {"Authorization": "Bearer " + keys["normal"]}
        await db.execute(
            """UPDATE tenant_policies SET policy_json=jsonb_set(policy_json,'{features}',
               '{"capability.publishing.proofread@0.1.0":true}') WHERE tenant_id='normal'"""
        )
        public = "/v1/capabilities/publishing.proofread/run"
        for payload in (good, good["run"] | {"model": SECOND}):
            response = await client.post(public, headers=tenant, json=payload)
            assert response.status_code == 422
        response = await client.post(BASE + "/run", headers=tenant, json=good)
        assert response.status_code == 401
        assert len(worker.payloads) == start
        return len(worker.payloads)


async def timed_out(service, keys, worker):
    _, url, _, redis = service
    worker.replies = {MODEL: None}
    async with ContractClient(
        base_url=url,
        timeout=60,
        trust_env=False,
        headers={"Authorization": "Bearer " + keys["admin"]},
    ) as client:
        response = await client.post(BASE + "/run", json=body(MODEL))
    assert response.status_code == 504, response.text
    assert response.json()["detail"]["error"]["code"] == "TIMEOUT"
    assert not await redis.keys("provider_circuit:*")


async def direct():
    """Without llm-service the gateway reads the model name from the engine itself."""
    settings = {"LOCAL_TEXT_TRANSPORT": "direct", "LLM_ENGINE": "ollama"}
    text = json.dumps(reply(CASE["expected"]), ensure_ascii=False)
    async with (
        synthetic_engines() as engines,
        gateways(
            engines.port,
            include_upgraded=False,
            settings=settings,
            capability_models=LISTED,
        ) as (roles, keys, _),
        ContractClient(
            base_url=roles["fresh"][1],
            timeout=20,
            trust_env=False,
            headers={"Authorization": "Bearer " + keys["admin"]},
        ) as client,
    ):
        for name, status in ((None, 200), (TAGS[MODEL], 502)):
            scenario = engines.prepare(ollama=(answer(text, model=name),))
            response = await client.post(BASE + "/run", json=body(SECOND))
            assert response.status_code == status, response.text
            assert not scenario.errors
            ((_, _, sent),) = scenario.requests
            assert sent["model"] == TAGS[SECOND]
        error = response.json()["detail"]["error"]
        assert error["code"] == "MODEL_MISMATCH"


async def without_engine():
    worker = EvaluateWorker()
    server = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with (
        server,
        gateways(port, include_upgraded=False, device_profile="vps-cpu") as (
            roles,
            keys,
            _,
        ),
        ContractClient(
            base_url=roles["fresh"][1],
            trust_env=False,
            headers={"Authorization": "Bearer " + keys["admin"]},
        ) as client,
    ):
        preview = await client.get(BASE + "/versions/0.1.0")
        assert preview.json()["targets"] == []
        response = await client.post(BASE + "/run", json=body(MODEL))
        assert response.status_code == 403
    assert not worker.payloads


async def pinned():
    worker = EvaluateWorker()
    server = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with (
        server,
        gateways(port, cloud_port=port, capability_models=LISTED) as (roles, keys, _),
    ):
        for role in ROLES:
            calls = await exercise(roles[role], keys, worker)
        await timed_out(roles["fresh"], keys, worker)
    return calls


async def main():
    # The timeout check waits 45 seconds, so the separate installations run beside it.
    calls, _, _ = await asyncio.gather(pinned(), direct(), without_engine())
    print(f"evaluate: preview, pinned runs and refusals OK, {calls} synthetic calls")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    asyncio.run(main())
