"""Stored comparisons over the synthetic set, with synthetic replies.

The replies are built from the expected results, so the counts below are known in advance.
They prove planning, scoring, priority, recovery and storage. They do not measure a model."""

import asyncio
import json
import os
import signal
import time
from collections import Counter
from pathlib import Path
from uuid import UUID

import yaml

from tests.contract.client import ContractClient
from tests.fixtures.fixture import Worker, encode
from tests.parity.check_evaluate import LISTED, SECOND, SETTINGS, TAGS, THINKING
from tests.parity.check_glossary import PLAYGROUND, Glossaries
from tests.parity.check_text import cache_snapshot
from tests.parity.environment import EXE, MODEL, ROLES, ROOT, gateways

BASE = "/v1/admin/evaluations"
FOLDER = ROOT / "contracts/evaluation-sets/publishing.proofread.tr.v1"


def lines(name):
    text = (FOLDER / name).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


INPUTS = {row["case_id"]: row["input"] for row in lines("inputs.jsonl")}
LABELS = {row["case_id"]: row for row in lines("expected.jsonl")}
CLEAN = [name for name, row in LABELS.items() if row["verdict"] == "clean"]
WRONG = [name for name, row in LABELS.items() if row["verdict"] == "contradiction"]
AMBIGUOUS = [name for name, row in LABELS.items() if row["verdict"] == "ambiguous"]
ERRORS = sum(len(LABELS[name]["conflicts"]) for name in WRONG)
REASON = "Sentetik gerekçe."
PLAN = {
    "set_id": "publishing.proofread.tr",
    "set_version": "1.0.0",
    "capability_version": "0.1.0",
    "models": [MODEL, SECOND],
    "repeats": 1,
}


def quote(name, place):
    """What a model writes for a labelled place, with the occurrence if it needs one."""
    source, text = INPUTS[name][place["field"]], place["text"]
    hits = [
        at
        for at in range(len(source))
        if source.startswith(text, at)
        and not (at and source[at - 1].isnumeric() and text[0].isnumeric())
        and not (
            source[at + len(text) : at + len(text) + 1].isnumeric()
            and text[-1].isnumeric()
        )
    ]
    number = {} if len(hits) == 1 else {"occurrence": hits.index(place["start"]) + 1}
    return {"field": place["field"], "text": text} | number


def finding(spans):
    return {
        "kind": "meaning_conflict",
        "severity": "major",
        "action": "review",
        "spans": spans,
        "replacement": None,
        "reason": REASON,
    }


def right(name):
    """One correct finding for each labelled contradiction."""
    return [
        finding([quote(name, side[0]) for side in conflict])
        for conflict in LABELS[name]["conflicts"]
    ]


def wrong(name):
    words = INPUTS[name]["body"].split()
    unique = [w for w in words if INPUTS[name]["body"].count(w) == 1]
    return [finding([{"field": "body", "text": w} for w in unique[:2]])]


def completed(model, findings, **changes):
    if model == THINKING:
        model, changes = MODEL, {"thinking": True} | changes
    return {
        "status": "completed",
        "output": json.dumps({"findings": findings}, ensure_ascii=False),
        "model": model,
        "engine": "ollama",
        "engine_model": TAGS[model],
    } | changes


class SetWorker(Worker):
    """Recognizes a case by its text, because the request must not name it."""

    def __init__(self):
        super().__init__()
        self.sent = []
        self.confirmations = []
        self.special = {}
        self.block = None
        self.blocked = asyncio.Event()
        self.dropped = asyncio.Event()
        self.active = self.most = 0
        self.foreground = 0

    async def respond(self, reader, writer, first, payload, start):
        assert first == b"post /infer http/1.1"
        model = THINKING if payload.get("thinking") else payload["model"]
        try:
            data = json.loads(payload["input"])
            if "pairs" in data or "checklist" in data:
                # A second, bounded call within the current trial checks only
                # source passages and must reuse the chosen model.
                assert self.sent[-1][0] == model
                self.confirmations.append(self.sent[-1])
                assert REASON not in payload["input"]
                reread = "checklist" in data
                pairs = data["checklist" if reread else "pairs"]
                assert (
                    len(pairs)
                    == payload["response_schema"]["properties"]["answers"]["minItems"]
                )
                if reread:
                    assert data["article"]["body"] == INPUTS[self.sent[-1][1]]["body"]
                    assert "document_revision" not in data["article"]
                    assert "yayin-tr@" not in payload["input"]
                    response = {
                        "answers": [
                            {"a": a[0], "b": b[0], "result": "compatible"}
                            for a, b in pairs
                        ],
                        "other": [],
                    }
                else:
                    answer = {"a": "bir", "b": "iki", "result": "conflict"}
                    response = {"answers": [answer] * len(pairs)}
                data = encode(completed(model, [], output=json.dumps(response)))
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n"
                    % len(data)
                    + data
                )
                await writer.drain()
                return True
            document = data["document"]
        except ValueError:
            # A normal text request of a tenant.
            self.foreground += 1
            document = None
            data = completed(MODEL, [], output="tamam")
        if document is not None:
            self.active += 1
            self.most = max(self.most, self.active)
            try:
                (name,) = [
                    n
                    for n, row in INPUTS.items()
                    if (row["body"], row.get("title"))
                    == (document["body"], document.get("title"))
                ]
                raw = json.dumps(payload, ensure_ascii=False)
                assert "yayin-tr@" not in raw and "T01" not in raw
                assert name not in raw
                # Instructions can discuss conflicts. Neither the label key
                # nor the scoring data may appear in the document payload.
                assert '"conflicts"' not in raw and r"\"conflicts\"" not in raw
                assert "conflicts" not in payload["input"]
                if "schedule_change" in data:
                    assert set(data) == {"document", "schedule_change"}
                    schedule = data["schedule_change"]
                    assert set(schedule) == {"current", "superseded"}
                    assert schedule["current"] != schedule["superseded"]
                    assert all(v and v in document["body"] for v in schedule.values())
                assert "document_revision" not in document
                note = LABELS[name]["note"]
                assert not note or note not in raw, "an expected result reached a model"
                self.sent.append((model, name))
                if self.block == (model, name):
                    self.blocked.set()
                    # Only the gateway may end this call.
                    assert await asyncio.wait_for(reader.read(1), 40) == b""
                    self.dropped.set()
                    return False
                make = self.special.get((model, name), self.special.get(model, right))
                data = make(name)
                if isinstance(data, list):
                    data = completed(model, data)
            finally:
                self.active -= 1
        data = encode(data)
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n"
            % len(data)
            + data
        )
        await writer.drain()
        return True

    def hold(self, model, name):
        self.block = (model, name)
        self.blocked.clear()
        self.dropped.clear()


class Client:
    def __init__(self, url, key):
        self.http = ContractClient(
            base_url=url,
            timeout=20,
            trust_env=False,
            headers={"Authorization": "Bearer " + key},
        )

    async def __aenter__(self):
        await self.http.__aenter__()
        return self

    async def __aexit__(self, *args):
        await self.http.__aexit__(*args)

    async def call(self, method, path, status, code=None, **options):
        response = await self.http.request(method, BASE + path, **options)
        value = response.json() if response.content else {}
        found = value.get("detail", {}).get("error", {}).get("code")
        assert (response.status_code, found) == (status, code), response.text[:300]
        return value

    async def start(self, **changes):
        run = await self.call("POST", "/runs", 202, json=PLAN | changes)
        assert run["state"] == "running" and run["finished"] == 0
        return run["id"]

    async def until(self, run, check, seconds=60):
        deadline = time.monotonic() + seconds
        while True:
            report = await self.call("GET", f"/runs/{run}", 200)
            if check(report["run"]):
                return report
            assert time.monotonic() < deadline, report["run"]
            await asyncio.sleep(0.1)

    async def finished(self, run, seconds=60):
        return await self.until(run, lambda r: r["state"] != "running", seconds)


def outcomes(report, slot):
    return {t["case_id"]: t for t in report["trials"] if t["slot"] == slot}


async def refusals(client):
    listed = (await client.call("GET", "/sets", 200))["sets"]
    assert len(listed) == 1 and listed[0]["capability_versions"] == ["0.1.0", "0.2.0"]
    assert listed[0]["locale"] == "tr"
    counts = ("cases", "clean", "contradictory", "ambiguous", "expected_errors")
    assert [listed[0][key] for key in counts] == [52, 31, 18, 3, 19]
    assert (len(CLEAN), len(WRONG), len(AMBIGUOUS), ERRORS) == (31, 18, 3, 19)
    for change in (
        {"models": []},
        {"models": [MODEL, MODEL]},
        {"models": [MODEL, SECOND, MODEL]},
        {"repeats": 0},
        {"repeats": 4},
        {"repeats": 1.5},
        {"glossary": "yayin-tr@1"},
        {"glossary": None},
        {"capability_version": "0.2.0"},
        # There is no way to send or store an own text.
        {"cases": [{"input": INPUTS[CLEAN[0]]}]},
        {"fallback": MODEL},
    ):
        await client.call("POST", "/runs", 422, "INVALID_REQUEST", json=PLAN | change)
    for change, status, code in (
        ({"set_id": "own"}, 404, "EVALUATION_SET_NOT_FOUND"),
        ({"set_version": "2.0.0"}, 404, "EVALUATION_SET_NOT_FOUND"),
        ({"capability_version": "0.1.1"}, 404, "CAPABILITY_NOT_FOUND"),
        ({"models": ["missing"]}, 403, "TARGET_NOT_ALLOWED"),
        ({"models": [MODEL, "tool-model"]}, 403, "TARGET_NOT_ALLOWED"),
    ):
        await client.call("POST", "/runs", status, code, json=PLAN | change)
    unknown = "/runs/" + str(UUID(int=1))
    for method, path in (
        ("GET", unknown),
        ("DELETE", unknown),
        ("POST", unknown + "/cancel"),
        ("GET", unknown + "/cases/TR-01"),
    ):
        await client.call(method, path, 404, "EVALUATION_NOT_FOUND")
    await client.call("GET", "/runs/other", 422, "INVALID_REQUEST")
    assert (await client.call("GET", "/runs", 200))["runs"] == []


async def full(client, db, redis, worker):
    """Both models over the whole set, then marks, a second report and deletion."""
    policies = await db.fetch("SELECT * FROM tenant_policies ORDER BY tenant_id")
    failing, refused, unconfirmed = CLEAN[1], CLEAN[2], WRONG[0]
    worker.special = {
        (MODEL, CLEAN[0]): wrong,
        # The second model finds nothing, apart from three answers that do not count.
        SECOND: lambda name: [],
        (SECOND, failing): lambda name: {"status": "failed", "error": "x"},
        (SECOND, refused): lambda name: completed(SECOND, [], output="{}"),
        (SECOND, unconfirmed): lambda name: completed(
            SECOND, [], engine_model=TAGS[MODEL]
        ),
    }
    worker.sent.clear()
    worker.confirmations.clear()
    run = await client.start()
    await client.call("POST", "/runs", 409, "EVALUATION_RUNNING", json=PLAN)
    await client.call("DELETE", f"/runs/{run}", 409, "EVALUATION_RUNNING")
    report = await client.finished(run)

    head = report["run"]
    assert (head["state"], head["planned"], head["finished"]) == ("completed", 104, 104)
    assert head["created_by"] == "platform-admin" and head["stop_reason"] is None
    assert [
        (t["slot"], t["model"], t["engine_model"], t["confirmed_models"], t["thinking"])
        for t in head["targets"]
    ] == [
        ("A", MODEL, TAGS[MODEL], [TAGS[MODEL]], None),
        ("B", SECOND, TAGS[SECOND], [TAGS[SECOND]], None),
    ]
    # One call at a time, one model after the other. Only an unreachable engine is asked again.
    order = list(INPUTS)
    again = order.index(failing)
    expected = [(MODEL, name) for name in order] + [(SECOND, name) for name in order]
    expected[52 + again : 52 + again] = [(SECOND, failing)] * 2
    assert worker.sent == expected and worker.most == 1 and not worker.errors
    assert worker.confirmations == [
        (MODEL, name)
        for name in order
        if name in WRONG and len(INPUTS[name]["body"]) > 512
    ]

    a, b = outcomes(report, "A"), outcomes(report, "B")
    assert {t["state"] for t in a.values()} == {"answered"}
    assert Counter(s for t in a.values() for s in t["conflicts"]) == {"correct": ERRORS}
    assert [n for n in CLEAN if "false" in a[n]["marks"]] == [CLEAN[0]]
    assert all(
        a[n]["marks"] == ["unscored"] and not a[n]["conflicts"] for n in AMBIGUOUS
    )
    found = {
        n: (t["state"], t["code"]) for n, t in b.items() if t["state"] != "answered"
    }
    assert found == {
        failing: ("failed", "INFERENCE_FAILED"),
        refused: ("refused", "ANSWER_FORMAT"),
        unconfirmed: ("refused", "MODEL_MISMATCH"),
    }
    # A refused answer is not a missed error.
    missed = Counter(s for t in b.values() for s in t["conflicts"])
    assert missed == {"missed": ERRORS - len(LABELS[unconfirmed]["conflicts"])}
    assert all(t["duration_ms"] is not None for t in report["trials"])
    outline = {c["id"]: (c["verdict"], c["expected_errors"]) for c in report["cases"]}
    assert outline == {
        name: (
            row["verdict"],
            len(row["conflicts"]) if row["verdict"] == "contradiction" else 0,
        )
        for name, row in LABELS.items()
    }
    assert REASON not in json.dumps(report, ensure_ascii=False)

    # A number leads to the text, the expected result and the findings.
    detail = await client.call("GET", f"/runs/{run}/cases/{WRONG[1]}", 200)
    assert detail["input"]["body"] == INPUTS[WRONG[1]]["body"]
    assert detail["expected"] == LABELS[WRONG[1]]["conflicts"]
    assert [len(t["findings"]) for t in detail["trials"]] == [
        len(LABELS[WRONG[1]]["conflicts"]),
        0,
    ]
    for item in detail["trials"][0]["findings"]:
        for span in item["spans"]:
            source = detail["input"][span["field"]]
            assert source[span["start"] : span["end"]] == span["text"]
    await client.call("GET", f"/runs/{run}/cases/XX-01", 404, "EVALUATION_NOT_FOUND")

    # People mark findings. The automatic result stays as it was.
    place = a[CLEAN[0]]["position"]
    path = f"/runs/{run}/trials/{place}/findings"
    for verdict in ("false", "correct", None, "false"):
        await client.call("PUT", path + "/1/mark", 204, json={"verdict": verdict})
        now = outcomes(await client.call("GET", f"/runs/{run}", 200), "A")[CLEAN[0]]
        marks = [(r["finding"], r["verdict"], r["marked_by"]) for r in now["reviews"]]
        assert marks == ([(1, verdict, "platform-admin")] if verdict else [])
        assert now["marks"] == ["false"]
    assert now["reviews"][0]["marked_at"].endswith("Z")
    for bad in ({}, {"verdict": "maybe"}, {"verdict": "false", "note": "x"}):
        await client.call("PUT", path + "/1/mark", 422, "INVALID_REQUEST", json=bad)
    for target in (
        path + "/2/mark",
        f"/runs/{run}/trials/{b[failing]['position']}/findings/1/mark",
    ):
        body = {"verdict": "correct"}
        await client.call("PUT", target, 404, "EVALUATION_NOT_FOUND", json=body)

    # The same plan again is a new report, and the old one stays.
    worker.special = {}
    second = await client.start(models=[SECOND], repeats=2)
    repeated = await client.finished(second)
    assert repeated["run"]["planned"] == 104
    assert Counter(t["repeat"] for t in repeated["trials"]) == {1: 52, 2: 52}
    listed = (await client.call("GET", "/runs", 200))["runs"]
    assert [r["id"] for r in listed] == [second, run]
    assert listed[1] == head

    # Neither tenants nor live routing noticed. Each accepted answer counts as one request.
    assert policies == await db.fetch(
        "SELECT * FROM tenant_policies ORDER BY tenant_id"
    )
    assert not await cache_snapshot(redis)
    assert not await redis.keys("provider_circuit:*")
    assert not await db.fetchval("SELECT count(*) FROM capability_runs")
    # A comparison can run across UTC midnight and write two daily rows.
    usage = await db.fetch(
        "SELECT tenant_id,sum(request_count) FROM usage_daily GROUP BY tenant_id"
    )
    assert [tuple(r) for r in usage] == [("__platform_playground__", 104 - 3 + 104)]

    await client.call("DELETE", f"/runs/{run}", 204)
    await client.call("GET", f"/runs/{run}", 404, "EVALUATION_NOT_FOUND")
    left = "SELECT count(*) FROM {} WHERE {}=$1::text::uuid"
    for table, key in (
        ("evaluation_runs", "id"),
        ("evaluation_trials", "run_id"),
        ("evaluation_marks", "run_id"),
    ):
        assert not await db.fetchval(left.format(table, key), run)
    audit = await db.fetch("SELECT * FROM audit_log ORDER BY created_at")
    actions = Counter(r["action"] for r in audit)
    assert actions == {
        "evaluation.start": 2,
        "evaluation.mark": 4,
        "evaluation.delete": 1,
    }
    record = str([r["details_json"] for r in audit])
    assert run in record and REASON not in record
    assert not any(row["body"][:20] in record for row in INPUTS.values())


async def terminology(client, db, worker, keys):
    """Only a published Evaluate version in the set language may enter the plan."""
    admin = Glossaries(client.http, keys)
    await admin.ready(1, tenant="normal", glossary_id="other")
    await admin.ready(1, tenant=PLAYGROUND, glossary_id="other-language", language="en")
    draft = await admin.draft(tenant=PLAYGROUND)
    plan = {"capability_version": "0.2.0", "glossary": draft["glossary"]}
    worker.sent.clear()
    for reference in ("other@1", "other-language@1", "yayin-tr@1"):
        await client.call(
            "POST",
            "/runs",
            404,
            "GLOSSARY_NOT_FOUND",
            json=PLAN | plan | {"glossary": reference},
        )
    assert not worker.sent
    assert not await db.fetchval(
        "SELECT count(*) FROM evaluation_runs WHERE state='running'"
    )
    await admin.publish(plan["glossary"], tenant=PLAYGROUND)
    # The selected version is usable independently of the active one.
    await admin.select(await admin.ready(1, tenant=PLAYGROUND), tenant=PLAYGROUND)
    run = await client.start(**plan)
    report = await client.finished(run)
    assert report["run"]["glossary"] == "yayin-tr@1"
    assert report["run"]["state"] == "completed"
    assert len(worker.sent) == 104
    detail = await client.call("GET", f"/runs/{run}/cases/TR-01", 200)
    for trial in detail["trials"]:
        assert trial["terminology"] == "complete"
        assert trial["marks"] == ["terminology"] and not trial["conflicts"]
        assert trial["findings"][0]["source"] == "yayin-tr@1/T01"
        assert trial["findings"][0]["preferred"] == "bağlantı"
    position = detail["trials"][0]["position"]
    await client.call(
        "PUT",
        f"/runs/{run}/trials/{position}/findings/1/mark",
        204,
        json={"verdict": "correct"},
    )
    reread = await client.call("GET", f"/runs/{run}", 200)
    assert reread["trials"][position - 1]["reviews"][0]["verdict"] == "correct"
    assert (await admin.call("GET", "", 200, tenant=PLAYGROUND))[
        "active"
    ] == "yayin-tr@2"
    # Simulate recovery from an incomplete copy. The active version must never
    # replace a missing pin, and the broken plan must release the one running slot.
    async with db.transaction():
        await db.execute(
            """DELETE FROM glossary_versions
               WHERE tenant_id=$1 AND glossary_id='yayin-tr' AND version=1""",
            PLAYGROUND,
        )
        await db.execute(
            """UPDATE evaluation_runs SET state='running',finished_at=NULL,
               lease_id=NULL,lease_until=NULL WHERE id=$1::text::uuid""",
            run,
        )
        await db.execute(
            """UPDATE evaluation_trials SET state='pending',findings=NULL,score=NULL,
               finished_at=NULL WHERE run_id=$1::text::uuid AND position=104""",
            run,
        )
    recovered = await client.finished(run, 15)
    assert recovered["run"]["stop_reason"] == "glossary_unavailable"
    assert recovered["run"]["state"] == "incomplete"
    assert len(worker.sent) == 104
    again = await client.start(models=[MODEL])
    await client.call("POST", f"/runs/{again}/cancel", 200)


async def cancelled(client, worker):
    worker.special = {}
    worker.hold(MODEL, list(INPUTS)[3])
    run = await client.start(models=[MODEL])
    await asyncio.wait_for(worker.blocked.wait(), 20)
    calls = len(worker.sent)
    head = await client.call("POST", f"/runs/{run}/cancel", 200)
    assert (head["state"], head["cancelled_by"]) == ("cancelled", "platform-admin")
    await asyncio.wait_for(worker.dropped.wait(), 5)
    worker.block = None
    # Repeating it changes nothing, and the finished part stays readable.
    assert await client.call("POST", f"/runs/{run}/cancel", 200) == head
    report = await client.finished(run)
    states = Counter(t["state"] for t in report["trials"])
    assert states == {"answered": 3, "pending": 49} and report["run"]["finished"] == 3
    # A new run can start at once.
    other = await client.start(models=[MODEL])
    await client.finished(other)
    assert len(worker.sent) == calls + 52


async def priority(client, url, keys, db, redis, worker):
    """A queued job and a tenant request interrupt the call. It is repeated later."""
    order = list(INPUTS)
    worker.sent.clear()
    worker.hold(MODEL, order[2])
    run = await client.start(models=[MODEL])
    await asyncio.wait_for(worker.blocked.wait(), 20)
    await db.execute(
        "INSERT INTO jobs(id,tenant_id,job_type,payload_json) VALUES ('first','normal','synthetic','{}')"
    )
    await asyncio.wait_for(worker.dropped.wait(), 5)
    report = await client.until(run, lambda r: r["waiting"] == "normal_work", 5)
    assert report["trials"][2]["state"] == "pending"
    for status in ("queued", "processing"):
        await db.execute("UPDATE jobs SET status=$1 WHERE id='first'", status)
        calls = len(worker.sent)
        await asyncio.sleep(1.5)
        assert len(worker.sent) == calls, "a call started before the waiting job"

    worker.hold(MODEL, order[5])
    await db.execute("DELETE FROM jobs")
    await asyncio.wait_for(worker.blocked.wait(), 10)
    async with ContractClient(base_url=url, timeout=20, trust_env=False) as tenant:
        started = time.monotonic()
        response = await tenant.post(
            "/v1/text/generate",
            headers={"Authorization": "Bearer " + keys["normal"]},
            json={"tenant_id": "normal", "input": "Kısa bir selam yaz."},
        )
        assert response.status_code == 200, response.text
        assert time.monotonic() - started < 3
    await asyncio.wait_for(worker.dropped.wait(), 5)
    assert worker.foreground == 1

    worker.hold(MODEL, order[8])
    await asyncio.wait_for(worker.blocked.wait(), 10)
    worker.block = None
    await redis.set("platform:maintenance_mode", "true")
    await db.execute(
        "INSERT INTO jobs(id,tenant_id,job_type,payload_json) VALUES ('next','normal','synthetic','{}')"
    )
    await asyncio.wait_for(worker.dropped.wait(), 5)
    await db.execute("DELETE FROM jobs")
    await client.until(run, lambda r: r["waiting"] == "maintenance", 10)
    await redis.delete("platform:maintenance_mode")
    report = await client.finished(run)
    assert report["run"]["state"] == "completed"
    assert {t["state"] for t in report["trials"]} == {"answered"}
    # Only the three interrupted calls were made twice.
    twice = {name for (_, name), count in Counter(worker.sent).items() if count == 2}
    assert twice == {order[2], order[5], order[8]} and len(worker.sent) == 55


async def restart(service, keys, worker, cpu):
    """A run continues after a crash and after a planned stop, without repeating results."""
    pid, url, _, _ = service
    order, children = list(INPUTS), []
    worker.sent.clear()
    worker.hold(MODEL, order[4])

    async def boot():
        child = await asyncio.create_subprocess_exec(
            str(EXE),
            env=keys["console_env"]["fresh"],
            cwd=keys["console_env"]["fresh"]["BABILUS_TEST_DIR"],
            stdout=asyncio.subprocess.PIPE,
        )
        os.sched_setaffinity(child.pid, {cpu})
        children.append(child)
        port = int(await asyncio.wait_for(child.stdout.readline(), 10))
        return child, f"http://127.0.0.1:{port}"

    try:
        async with Client(url, keys["admin"]) as client:
            admin = Glossaries(client.http, keys)
            reference = await admin.ready(1, tenant=PLAYGROUND)
            run = await client.start(
                models=[MODEL], capability_version="0.2.0", glossary=reference
            )
            await asyncio.wait_for(worker.blocked.wait(), 20)
            await admin.select(
                await admin.ready(1, tenant=PLAYGROUND), tenant=PLAYGROUND
            )
            os.kill(pid, signal.SIGKILL)
        await asyncio.wait_for(worker.dropped.wait(), 5)
        worker.hold(MODEL, order[9])
        child, url = await boot()
        # The lease of the crashed process has to run out first.
        await asyncio.wait_for(worker.blocked.wait(), 25)
        child.terminate()
        started = time.monotonic()
        assert await asyncio.wait_for(child.wait(), 8) == 0
        await asyncio.wait_for(worker.dropped.wait(), 5)
        worker.block = None
        _, url = await boot()
        async with Client(url, keys["admin"]) as client:
            await client.until(run, lambda r: r["finished"] > 9, 8)
            assert time.monotonic() - started < 14, "a planned stop kept the lease"
            report = await client.finished(run)
            assert report["run"]["glossary"] == reference
            assert all(t["terminology"] == "complete" for t in report["trials"])
        assert report["run"]["state"] == "completed"
        assert {t["state"] for t in report["trials"]} == {"answered"}
        repeated = {n for (_, n), count in Counter(worker.sent).items() if count > 1}
        assert repeated == {order[4], order[9]} and len(worker.sent) == 54
    finally:
        for child in children:
            if child.returncode is None:
                child.kill()
                await child.wait()


def replace(path, text):
    """The gateway may read the catalog at any moment, so it never sees half a file."""
    new = path.with_suffix(".new")
    new.write_text(text)
    new.replace(path)


async def withdrawn(service, keys, worker):
    """A model that the operator removes during a run receives nothing more."""
    _, url, _, _ = service
    root = Path(keys["console_env"]["fresh"]["BABILUS_TEST_DIR"])
    path = root / "config/devices/profiles.yaml"
    original = path.read_text()
    profiles = yaml.safe_load(original)
    del profiles["profiles"]["dev-local"]["capability_models"][SECOND]
    worker.special = {}
    worker.sent.clear()
    worker.hold(MODEL, list(INPUTS)[1])
    async with Client(url, keys["admin"]) as client:
        run = await client.start()
        await asyncio.wait_for(worker.blocked.wait(), 20)
        try:
            replace(path, yaml.safe_dump(profiles))
            # Any interruption repeats the held call.
            worker.block = None
            await service[2].execute(
                "INSERT INTO jobs(id,tenant_id,job_type,payload_json) VALUES ('x','normal','synthetic','{}')"
            )
            await asyncio.wait_for(worker.dropped.wait(), 5)
            await service[2].execute("DELETE FROM jobs")
            report = await client.finished(run)
        finally:
            replace(path, original)
    assert report["run"]["state"] == "incomplete"
    assert report["run"]["stop_reason"] == "calls_blocked"
    b = outcomes(report, "B").values()
    assert {(t["state"], t["code"]) for t in b} == {("blocked", "TARGET_NOT_ALLOWED")}
    assert {model for model, _ in worker.sent} == {MODEL}


async def with_thinking(service, keys, worker):
    """One model with and without thinking. The long call gives way, and the report names it."""
    _, url, db, _ = service
    root = Path(keys["console_env"]["fresh"]["BABILUS_TEST_DIR"])
    path = root / "config/devices/profiles.yaml"
    original = path.read_text()
    order = list(INPUTS)
    worker.special = {
        (THINKING, order[0]): lambda name: {
            "status": "failed",
            "error": "x",
            "code": "OUTPUT_LIMIT_REACHED",
        }
    }
    worker.sent.clear()
    worker.hold(THINKING, order[2])
    async with Client(url, keys["admin"]) as client:
        run = await client.start(models=[MODEL, THINKING])
        await asyncio.wait_for(worker.blocked.wait(), 40)
        worker.block = None
        await db.execute(
            "INSERT INTO jobs(id,tenant_id,job_type,payload_json) VALUES ('t','normal','synthetic','{}')"
        )
        await asyncio.wait_for(worker.dropped.wait(), 5)
        await db.execute("DELETE FROM jobs")
        report = await client.finished(run)
        assert report["run"]["state"] == "completed"
        assert [
            (t["model"], t["engine_model"], t["confirmed_models"], t["thinking"])
            for t in report["run"]["targets"]
        ] == [
            (MODEL, TAGS[MODEL], [TAGS[MODEL]], None),
            (THINKING, TAGS[MODEL], [TAGS[MODEL]], SETTINGS),
        ]
        states = {n: (t["state"], t["code"]) for n, t in outcomes(report, "B").items()}
        assert states.pop(order[0]) == ("failed", "OUTPUT_LIMIT_REACHED")
        assert set(states.values()) == {("answered", None)}
        assert (
            Counter(worker.sent)[(THINKING, order[2])] == 2 and len(worker.sent) == 105
        )

        # A report from before the setting existed reads as thinking off.
        await db.execute(
            """UPDATE evaluation_runs SET targets=(SELECT jsonb_agg(t-'thinking')
               FROM jsonb_array_elements(targets) t) WHERE id=$1::text::uuid""",
            run,
        )
        old = await client.call("GET", f"/runs/{run}", 200)
        assert [t["thinking"] for t in old["run"]["targets"]] == [None, None]

        # Other limits during a run would mix two settings in one report.
        profiles = yaml.safe_load(original)
        listed = profiles["profiles"]["dev-local"]["capability_models"]
        listed[THINKING]["max_tokens"] += 1
        worker.special = {}
        worker.sent.clear()
        worker.hold(MODEL, order[1])
        run = await client.start(models=[MODEL, THINKING])
        await asyncio.wait_for(worker.blocked.wait(), 20)
        try:
            replace(path, yaml.safe_dump(profiles))
            worker.block = None
            await db.execute(
                "INSERT INTO jobs(id,tenant_id,job_type,payload_json) VALUES ('u','normal','synthetic','{}')"
            )
            await asyncio.wait_for(worker.dropped.wait(), 5)
            await db.execute("DELETE FROM jobs")
            report = await client.finished(run)
        finally:
            replace(path, original)
        assert report["run"]["stop_reason"] == "calls_blocked"
        b = outcomes(report, "B").values()
        assert {(t["state"], t["code"]) for t in b} == {("blocked", "TARGET_CHANGED")}


async def serve(work, together, **options):
    worker = SetWorker()
    server = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with (
        server,
        gateways(port, capability_models=LISTED, console=True, **options) as found,
    ):
        # Starting or stopping an installation blocks this process for seconds. A call of
        # another one would look slow, and the runner tells a dead engine by its speed.
        await together.wait()
        await work(worker, *found)
        await together.wait()
    assert not worker.errors


async def stored(worker, roles, keys, _):
    for role in ROLES:
        _, url, db, redis = roles[role]
        async with Client(url, keys["admin"]) as client:
            await refusals(client)
            await full(client, db, redis, worker)
            await terminology(client, db, worker, keys)


async def interrupted(worker, roles, keys, cpu):
    _, url, db, redis = roles["fresh"]
    async with Client(url, keys["admin"]) as client:
        await cancelled(client, worker)
        await priority(client, url, keys, db, redis, worker)
    await withdrawn(roles["fresh"], keys, worker)
    await with_thinking(roles["fresh"], keys, worker)
    await restart(roles["fresh"], keys, worker, cpu)


async def engine_away(worker, roles, keys, _):
    """A dead engine ends the run early instead of filling the report with failures."""
    worker.special = {MODEL: lambda name: {"status": "failed", "error": "x"}}
    async with Client(roles["fresh"][1], keys["admin"]) as client:
        run = await client.start(models=[MODEL])
        await client.until(run, lambda r: r["waiting"] == "engine_unavailable", 10)
        report = await client.finished(run, 80)
    head = report["run"]
    assert (head["state"], head["stop_reason"]) == ("incomplete", "engine_failing")
    assert Counter(t["state"] for t in report["trials"]) == {"failed": 5, "pending": 47}
    assert len(worker.sent) == 15


async def main():
    # Three separate installations run side by side, because each spends its time waiting.
    together = asyncio.Barrier(3)
    await asyncio.gather(
        serve(stored, together),
        serve(interrupted, together, include_upgraded=False),
        serve(engine_away, together, include_upgraded=False),
    )
    print("evaluation runs: plan, report, marks, priority, recovery and deletion OK")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    asyncio.run(main())
