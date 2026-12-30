"""Manage a glossary and run publishing.proofread 0.2.0 with fixed synthetic model replies.

The terms are synthetic. Fixed replies do not measure a model. check_console.py refuses each
role on the admin operations."""

import asyncio
import json
from uuid import UUID

from jsonschema import Draft202012Validator

from tests.contract.client import ContractClient
from tests.fixtures.fixture import HIDDEN
from tests.parity.check_evaluate import EvaluateWorker, completed
from tests.parity.check_proofread import (
    NAME,
    PATH,
    ROUTE,
    ProofreadWorker,
    policy_patch,
)
from tests.parity.check_proofread import reply as model_reply
from tests.parity.check_text import cache_snapshot, patch_policy
from tests.parity.environment import MODEL, ROLES, ROOT, gateways
from tools.lib.capability_packs import load_pack

VERSION = "0.2.0"
GRANT = f"capability.{NAME}@{VERSION}"
FOLDER = ROOT / "capabilities/publishing/proofread-0.2.0"
PACK = load_pack(FOLDER)
CASES = [
    json.loads(line)
    for line in (FOLDER / "eval/cases.jsonl").read_text(encoding="utf-8").splitlines()
]
ENTRIES = CASES[0]["glossary"]["entries"]
DRAFT = {"glossary_id": "yayin-tr", "language": "tr", "entries": ENTRIES}
PLAYGROUND = "__platform_playground__"


def reply(report):
    """Only the model's own findings. The gateway adds the terms."""
    own = [f for f in report["findings"] if f["kind"] != "terminology"]
    return model_reply({"findings": own})


def access(grant=True, **changes):
    patch = policy_patch(**changes)
    patch["features"][GRANT] = grant
    patch["capability_data_classes"] = {GRANT: "public"}
    return patch


class Glossaries:
    """The admin operations with the platform key."""

    def __init__(self, client, keys):
        self.client = client
        self.headers = {"Authorization": "Bearer " + keys["admin"]}

    async def call(self, method, path, status, code=None, tenant="normal", body=None):
        response = await self.client.request(
            method,
            f"/v1/admin/tenants/{tenant}/glossary{path}",
            headers=self.headers,
            json=body,
        )
        value = response.json()
        found = value.get("detail", {}).get("error", {}).get("code")
        assert (response.status_code, found) == (status, code), response.text[:300]
        return value

    async def draft(self, status=201, code=None, tenant="normal", **changes):
        return await self.call(
            "POST", "/versions", status, code, tenant, DRAFT | changes
        )

    async def publish(self, reference, status=200, code=None, tenant="normal"):
        path = f"/versions/{reference}/publish"
        return await self.call("POST", path, status, code, tenant)

    async def select(
        self, reference, required=False, status=200, code=None, tenant="normal"
    ):
        body = {"glossary": reference, "required": required}
        return await self.call("PUT", "/active", status, code, tenant, body)

    async def ready(self, count, tenant="normal", **changes):
        """Publish `count` versions of the example glossary."""
        for _ in range(count):
            made = await self.draft(tenant=tenant, **changes)
            await self.publish(made["glossary"], tenant=tenant)
        return made["glossary"]


async def trial(admin, db):
    """A draft finds the same terms in a short text as a run would, and keeps nothing."""

    async def rows():
        tables = await db.fetch(
            "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY 1"
        )
        return [await db.fetch(f"SELECT * FROM {t['tablename']}") for t in tables]

    path = "/versions/yayin-tr@1/check"
    before = await rows()
    for body in (
        {},
        {"text": " "},
        {"text": "a" * 4097},
        {"text": "a\0"},
        {"text": "a", "glossary": "yayin-tr@1"},
    ):
        await admin.call("POST", path, 422, "INVALID_REQUEST", body=body)
    term = CASES[0]["expected"]["findings"][1] | {"source": "yayin-tr@1/T01"}
    body = CASES[0]["input"]["body"]
    value = await admin.call("POST", path, 200, body={"text": body})
    expected = {"glossary": "yayin-tr@1", "status": "complete", "findings": [term]}
    assert value == expected
    value = await admin.call("POST", path, 200, body={"text": "Linki " * 201})
    assert (value["status"], len(value["findings"])) == ("limit_reached", 200)
    value = await admin.call("POST", path, 200, body={"text": "Temiz metin."})
    assert (value["status"], value["findings"]) == ("complete", [])
    assert await rows() == before


async def administration(service, keys):
    _, url, db, _ = service
    async with ContractClient(base_url=url, timeout=8, trust_env=False) as client:
        admin = Glossaries(client, keys)
        empty = {"tenant_id": "normal", "active": None, "required": False}
        assert await admin.call("GET", "", 200) == empty | {"versions": []}
        for method, path, body in (
            ("GET", "", None),
            ("GET", "/versions/yayin-tr@1", None),
            ("POST", "/versions", DRAFT),
            ("POST", "/versions/yayin-tr@1/publish", None),
            ("POST", "/versions/yayin-tr@1/check", {"text": "x"}),
            ("PUT", "/active", {"glossary": None, "required": True}),
        ):
            await admin.call(
                method, path, 404, "TENANT_NOT_SYNCED", tenant="missing", body=body
            )
        for changes in (
            {"entries": []},
            {"language": "de"},
            {"glossary_id": "a@1"},
            {"entries": [ENTRIES[0], ENTRIES[0]]},
            {"entries": [{**ENTRIES[0], "variants": ["bağlantı"]}]},
            {"entries": [{**ENTRIES[0], "note": "x"}]},
            {"tenant_id": "fallback"},
        ):
            await admin.draft(422, "INVALID_REQUEST", **changes)
        for body in ({}, {"glossary": None}, {"required": True}, {"glossary": 1}):
            await admin.call("PUT", "/active", 422, "INVALID_REQUEST", body=body)
        assert not await db.fetchval("SELECT count(*) FROM audit_log")
        assert not await db.fetchval("SELECT count(*) FROM glossary_selection")

        first = await admin.draft()
        assert (first["glossary"], first["status"]) == ("yayin-tr@1", "draft")
        assert first["entries"] == ENTRIES and first["conflicts"] == []
        await admin.select("yayin-tr@1", status=409, code="GLOSSARY_NOT_PUBLISHED")
        await trial(admin, db)
        published = await admin.publish("yayin-tr@1")
        assert published["status"] == "published"
        assert await admin.publish("yayin-tr@1") == published

        # Conflicting entries can be stored for review, never published.
        clash = {**ENTRIES[1], "variants": ["LİNK"]}
        made = await admin.draft(entries=[ENTRIES[0], clash])
        assert made["glossary"] == "yayin-tr@2"
        conflict = {"entry_ids": ["T01", "T02"], "reason": "SAME_VARIANT"}
        assert made["conflicts"] == [conflict]
        await admin.publish("yayin-tr@2", 409, "GLOSSARY_CONFLICT")
        assert (await admin.call("GET", "/versions/yayin-tr@2", 200)) == made

        # Drafts sent together get separate numbers.
        several = await asyncio.gather(*(admin.draft() for _ in range(4)))
        numbers = {item["glossary"] for item in several}
        assert numbers == {f"yayin-tr@{n}" for n in range(3, 7)}
        await admin.publish("yayin-tr@3")
        for reference in ("yayin-tr@1", "yayin-tr@3", "yayin-tr@1"):
            value = await admin.select(reference, required=True)
            assert (value["active"], value["required"]) == (reference, True)
        assert [v["glossary"] for v in value["versions"]] == [
            f"yayin-tr@{n}" for n in range(6, 0, -1)
        ]
        assert "variants" not in str(value)
        named = {v["glossary"] for v in value["versions"] if v["published_by"]}
        assert named == {"yayin-tr@1", "yayin-tr@3"}
        # The list is open to every role, so an address in the audit record stays out of it.
        await db.execute(
            "UPDATE audit_log SET actor='client:192.0.2.1' WHERE action='glossary.publish'"
        )
        value = await admin.call("GET", "", 200)
        assert not any(v["published_by"] for v in value["versions"])
        assert await admin.call("GET", "/versions/yayin-tr@1", 200) == published

        # Another workspace gets the same answer as for a version that never existed.
        for reference in ("yayin-tr@1", "yayin-tr@99", "yayin-tr@01", "other@1", "x"):
            missing = "GLOSSARY_NOT_FOUND"
            path = f"/versions/{reference}"
            await admin.call("GET", path, 404, missing, tenant="fallback")
            await admin.publish(reference, 404, missing, tenant="fallback")
            sample = {"text": "link"}
            await admin.call(
                "POST", f"{path}/check", 404, missing, tenant="fallback", body=sample
            )
            await admin.select(reference, status=404, code=missing, tenant="fallback")
        other = await admin.call("GET", "", 200, tenant="fallback")
        assert other["versions"] == [] and other["active"] is None

        records = await db.fetch(
            "SELECT action, tenant_id, details_json FROM audit_log ORDER BY created_at"
        )
        assert {row["tenant_id"] for row in records} == {"normal"}
        events = [(r["action"], json.loads(r["details_json"])) for r in records]
        assert [d for a, d in events if a == "glossary.publish"] == [
            {"glossary": "yayin-tr@1"},
            {"glossary": "yayin-tr@3"},
        ]
        assert [d for a, d in events if a == "glossary.activate"] == [
            {"glossary": f"yayin-tr@{new}", "previous": old, "required": True}
            for new, old in ((1, None), (3, "yayin-tr@1"), (1, "yayin-tr@3"))
        ]
        assert sum(a == "glossary.draft" for a, _ in events) == 6 == len(events) - 5
        for entry in ENTRIES:
            for text in (*entry["variants"], entry["preferred"], entry["reason"]):
                assert text not in str(events)
        value = await admin.select(None)
        assert (value["active"], value["required"]) == (None, False)


async def exercise(service, keys, worker):
    _, url, db, redis = service
    observations = []
    first = CASES[0]["input"]
    runs = 0

    async def policy(tenant="normal", **changes):
        await patch_policy(db, tenant, **access(**changes))

    async with ContractClient(base_url=url, timeout=8, trust_env=False) as client:
        admin = Glossaries(client, keys)

        async def run(
            status,
            code,
            output=None,
            document=first,
            tenant="normal",
            confirm=None,
            pairs=None,
            change=None,
            checklist=None,
        ):
            """output None means that the request must not reach the model."""
            nonlocal runs
            before = len(worker.payloads)
            worker.raw = json.dumps(output, ensure_ascii=False)
            worker.confirmation = None if confirm is None else json.dumps(confirm)
            if checklist is not None:
                worker.confirmation = worker.raw
            response = await client.post(
                PATH + "/run",
                headers={"Authorization": "Bearer " + keys[tenant]},
                json={"version": VERSION, "locale": "tr", "input": document},
            )
            assert response.status_code == status, (status, response.text[:300])
            assert HIDDEN not in response.text and not worker.errors
            assert len(worker.payloads) == before + int(output is not None) + int(
                confirm is not None
            )
            for phase, payload in enumerate(worker.payloads[before:]):
                # The model gets the document and never the glossary.
                sent = {k: v for k, v in document.items() if k != "document_revision"}
                data = json.loads(payload["input"])
                if checklist is not None:
                    assert phase == 0
                    assert data == {
                        "article": sent,
                        "checklist": checklist,
                        "schedule_change": change,
                    }
                elif phase == 1 and "checklist" in data:
                    assert data["article"] == sent
                    assert data["checklist"] == [
                        [
                            ["12", document["title"]],
                            ["13", "Zirve 13 Mayıs’ta başlayacak."],
                        ]
                    ]
                    assert "bad-output" not in json.dumps(payload)
                    assert payload["model"] == worker.payloads[before]["model"]
                elif phase == 1:
                    if change is not None:
                        assert data.pop("schedule_change") == change
                    assert data == {
                        "pairs": pairs
                        or [[document["title"], "Zirve 13 Mayıs’ta başlayacak."]]
                    }
                else:
                    if len(document["body"]) > 512:
                        assert len(data.pop("index")) <= 3
                    elif change is not None:
                        assert data.pop("schedule_change") == change
                    assert data == {"document": sent}
                raw = json.dumps(payload, ensure_ascii=False)
                for text in ("yayin-tr", "T01", "ısıtma çalışması", "Sentetik örnek"):
                    assert text not in raw, text
            value = response.json()
            if status == 200:
                UUID(value.pop("run_id"))
                runs += 1
                assert value["decision"]["code"] == code, value
            else:
                assert value["detail"]["error"]["code"] == code, value
            assert (
                await db.fetchval(
                    "SELECT coalesce(sum(request_count),0) FROM usage_daily"
                )
                == runs
            )
            assert not await cache_snapshot(redis)
            observations.append((status, value))
            return value.get("output")

        good = reply(CASES[0]["expected"])
        # The grant of 0.1.0 does not open the new version.
        await policy(grant=False)
        await run(404, "CAPABILITY_NOT_FOUND")
        await policy()

        await admin.select(None, required=True)
        await run(409, "GLOSSARY_REQUIRED")
        # A draft is not active, and a glossary in another language has no rules here.
        await admin.draft()
        await run(409, "GLOSSARY_REQUIRED")
        english = await admin.ready(1, glossary_id="house-en", language="en")
        await admin.select(english, required=True)
        await run(409, "GLOSSARY_REQUIRED")
        await admin.select(english)
        output = await run(200, "FINDINGS_REPORTED", good)
        assert output["glossary"] is None
        assert output["checks"]["terminology"]["status"] == "not_configured"

        # A model may quote two real positions but offer the same date twice.
        # Preserve the independent terminology check and report incomplete review.
        repeated = {
            **first,
            "title": "Panel 8 Nisan’da başlıyor",
            "body": "Panel 8 Nisan’da başlayacak. Program bugün duyuruldu.",
        }
        unsupported = {
            **good["findings"][0],
            "spans": [
                {"field": field, "text": "8 Nisan"} for field in ("title", "body")
            ],
        }
        output = await run(200, "PARTIAL_RESULT", {"findings": [unsupported]}, repeated)
        assert output["checks"]["consistency"] == {
            "status": "invalid_reply",
            "fields": [],
        }
        assert output["findings"] == []
        assert output["checks"]["terminology"]["status"] == "not_configured"
        clean = await run(200, "NO_FINDINGS", {"findings": []}, repeated)
        assert clean["status"] == clean["checks"]["consistency"]["status"] == "complete"

        assert "Yeni kalkış tarihi" not in worker.payloads[-1]["messages"][0]["content"]

        assert await admin.ready(3) == "yayin-tr@4"
        await admin.select("yayin-tr@4", required=True)
        detail = await client.get(
            f"{PATH}/versions/{VERSION}",
            headers={"Authorization": "Bearer " + keys["normal"]},
        )
        assert detail.json()["capability"]["modes"] == ["sync", "job"]
        assert detail.json()["example"]["input"] == first
        # An earlier date is context. Two competing current dates must still
        # reach the editor with their original offsets, even after rescheduling.
        rescheduled = {
            **first,
            "title": "Zirvenin yeni tarihi 12 Mayıs",
            "body": "İlk takvimde 9 Mayıs yazıyordu. Yeni tarih 12 Mayıs. Kayıt için link.",
        }
        clean = await run(
            200,
            "FINDINGS_REPORTED",
            {"findings": []},
            rescheduled,
            change={
                "superseded": "İlk takvimde 9 Mayıs yazıyordu.",
                "current": "Yeni tarih 12 Mayıs.",
            },
        )
        assert [f["kind"] for f in clean["findings"]] == ["terminology"]
        prompt = worker.payloads[-1]["messages"][0]["content"]
        assert "original date or time" in prompt
        assert "Yeni kalkış tarihi" in prompt
        changed = {**rescheduled, "body": rescheduled["body"].replace("12", "13")}
        checked = await run(200, "FINDINGS_REPORTED", good, changed)
        conflict, term = checked["findings"]
        assert term["kind"] == "terminology"
        assert [s["text"] for s in conflict["spans"]] == ["12 Mayıs", "13 Mayıs"]
        for span in conflict["spans"]:
            assert changed[span["field"]][span["start"] : span["end"]] == span["text"]

        # The superseded date can follow the current one. An empty first
        # reading needs no confirmation, and a rejected candidate must not
        # erase glossary findings. The second model call still decides.
        latest = "Yeni tarih 12 Mayıs."
        earlier = "İlk duyuruda 13 Mayıs yazıyordu."
        history = {**rescheduled, "body": f"{latest} {earlier} Kayıt için link."}
        change = {"superseded": earlier, "current": latest}
        clean = await run(
            200, "FINDINGS_REPORTED", {"findings": []}, history, change=change
        )
        assert prompt == worker.payloads[-1]["messages"][0]["content"]
        assert [f["kind"] for f in clean["findings"]] == ["terminology"]
        for verdict in ("compatible", "conflict", None):
            confirm = {
                "answers": [{"a": "12 Mayıs", "b": "13 Mayıs", "result": verdict}]
                if verdict
                else []
            }
            checked = await run(
                200,
                "FINDINGS_REPORTED" if verdict else "PARTIAL_RESULT",
                good,
                history,
                confirm=confirm,
                pairs=[[history["title"], earlier]],
                change=change,
            )
            assert checked["checks"]["consistency"]["status"] == (
                "complete" if verdict else "invalid_reply"
            )
            expected = (
                ["meaning_conflict", "terminology"]
                if verdict == "conflict"
                else ["terminology"]
            )
            assert [f["kind"] for f in checked["findings"]] == expected
            for entry in checked["findings"]:
                for span in entry["spans"]:
                    assert (
                        history[span["field"]][span["start"] : span["end"]]
                        == span["text"]
                    )

        # A different current value must reach the editor even when the
        # article also mentions a withdrawn plan.
        revised = {
            **rescheduled,
            "body": "Yeni tarih 13 Mayıs. İlk duyuruda 19 Mayıs yazıyordu. Kayıt için link.",
        }
        checked = await run(200, "FINDINGS_REPORTED", good, revised)
        assert [s["text"] for s in checked["findings"][0]["spans"]] == [
            "12 Mayıs",
            "13 Mayıs",
        ]

        replaced = {
            **rescheduled,
            "body": "Zirve için 9 Mayıs yerine 13 Mayıs seçildi. Kayıt için link.",
        }
        checked = await run(200, "FINDINGS_REPORTED", good, replaced)
        assert (
            "direction of the replacement"
            in worker.payloads[-1]["messages"][0]["content"]
        )
        conflict, term = checked["findings"]
        assert term["kind"] == "terminology"
        assert [s["text"] for s in conflict["spans"]] == ["12 Mayıs", "13 Mayıs"]
        for span in conflict["spans"]:
            assert replaced[span["field"]][span["start"] : span["end"]] == span["text"]

        # Keep count evidence and glossary offsets in the original text.
        # The dates in two versions of a plan do not belong to the count.
        counting = {
            **first,
            "title": "Geziye 42 öğrenci katılacak",
            "body": "Geziye 47 öğrenci katılacak. Eski tarih 3 Nisan. Yeni tarih 8 Nisan. Kayıt için link.",
        }
        checklist = [
            [["42", counting["title"]], ["47", "Geziye 47 öğrenci katılacak."]]
        ]
        for verdict in ("conflict", "compatible", None):
            output = {
                "answers": [
                    {
                        "a": "42",
                        "b": "47" if verdict else "8",
                        "result": verdict or "conflict",
                    }
                ],
                "other": [],
            }
            result = await run(
                200,
                "FINDINGS_REPORTED" if verdict else "PARTIAL_RESULT",
                output,
                counting,
                checklist=checklist,
                change={
                    "superseded": "Eski tarih 3 Nisan.",
                    "current": "Yeni tarih 8 Nisan.",
                },
            )
            assert result["checks"]["consistency"]["status"] == (
                "complete" if verdict else "invalid_reply"
            )
            assert result["findings"][-1]["kind"] == "terminology"
            if verdict == "conflict":
                conflict, _ = result["findings"]
                assert [s["text"] for s in conflict["spans"]] == ["42", "47"]
            else:
                assert len(result["findings"]) == 1
            for finding in result["findings"]:
                for span in finding["spans"]:
                    assert (
                        counting[span["field"]][span["start"] : span["end"]]
                        == span["text"]
                    )

        # Compare events in context. A venue cue must never decide the verdict.
        venues = ["Nil Salonu", "Kum Salonu"]
        left = "İlk gösteri Nil Salonu’nda yapılacak."
        proposal = {
            "findings": [
                {
                    **good["findings"][0],
                    "spans": [{"field": "body", "text": v} for v in venues],
                }
            ]
        }
        for event, verdict in (("Son", "compatible"), ("İlk", "conflict")):
            right = f"{event} gösteri Kum Salonu’nda yapılacak."
            doc = {
                **first,
                "title": "Şenlik programı",
                "body": left
                + " Arka plan bilgisi." * 33
                + " "
                + right
                + " Kayıt için link.",
            }
            checked = await run(
                200,
                "FINDINGS_REPORTED",
                proposal,
                doc,
                confirm={
                    "answers": [{"a": venues[0], "b": venues[1], "result": verdict}]
                },
                pairs=[[left, right]],
            )
            assert "venue" in worker.payloads[-1]["messages"][0]["content"]
            assert [f["kind"] for f in checked["findings"]] == (
                ["meaning_conflict", "terminology"]
                if verdict == "conflict"
                else ["terminology"]
            )

        # Confirmation is part of one request and leaves the terminology
        # report intact. A malformed verdict cannot turn it into an all-clear.
        long_doc = {**first, "body": first["body"] + " Arka plan bilgisi." * 35}
        for verdict, code in (
            ("compatible", "FINDINGS_REPORTED"),
            ("conflict", "FINDINGS_REPORTED"),
            (None, "PARTIAL_RESULT"),
        ):
            confirm = (
                {"answers": [{"a": "12 Mayıs", "b": "13 Mayıs", "result": verdict}]}
                if verdict
                else {"answers": []}
            )
            checked = await run(200, code, good, long_doc, confirm=confirm)
            assert checked["checks"]["terminology"]["status"] == "complete"
            assert checked["checks"]["consistency"]["status"] == (
                "complete" if verdict else "invalid_reply"
            )
            assert [f["kind"] for f in checked["findings"]] == (
                ["meaning_conflict", "terminology"]
                if verdict == "conflict"
                else ["terminology"]
            )
        # An empty first reply or a bad quote cannot settle competing values.
        # Review the original article once, with the same grant and usage record.
        conflict = {
            "answers": [{"a": "12", "b": "13", "result": "conflict"}],
            "other": [],
        }
        bad = {**good["findings"][0], "replacement": "bad-output"}
        for initial in [{"findings": []}, {"findings": [bad]}]:
            output = await run(
                200, "FINDINGS_REPORTED", initial, long_doc, confirm=conflict
            )
            assert [item["kind"] for item in output["findings"]] == [
                "meaning_conflict",
                "terminology",
            ]
            assert [span["text"] for span in output["findings"][0]["spans"]] == [
                "12",
                "13",
            ]
            assert output["findings"][0]["replacement"] is None
        for malformed in (
            {"answers": [], "other": []},
            {"answers": [{"a": "12", "b": "14", "result": "compatible"}], "other": []},
            {**conflict, "replacement": "13"},
        ):
            output = await run(
                200, "PARTIAL_RESULT", {"findings": [bad]}, long_doc, confirm=malformed
            )
            assert output["checks"]["consistency"]["status"] == "invalid_reply"
            assert [item["kind"] for item in output["findings"]] == ["terminology"]
        await policy(grant=False)
        await run(404, "CAPABILITY_NOT_FOUND", document=long_doc)
        await policy()
        outputs = Draft202012Validator(detail.json()["output_schema"])
        for case in CASES:
            expected = case["expected"]
            await admin.select("yayin-tr@4" if case["glossary"] else None)
            output = await run(
                200,
                "FINDINGS_REPORTED" if expected["findings"] else "NO_FINDINGS",
                reply(expected),
                case["input"],
            )
            assert output == expected, case["case_id"]
            outputs.validate(output)
            for finding in output["findings"]:
                for span in finding["spans"]:
                    source = case["input"][span["field"]]
                    assert source[span["start"] : span["end"]] == span["text"]
        await admin.select("yayin-tr@4", required=True)

        # The model cannot add a term, even one that is in the glossary.
        await run(
            200, "PARTIAL_RESULT", {"findings": [CASES[0]["expected"]["findings"][1]]}
        )

        # A failed model leaves a partial report with and without terms in the text.
        terms = [CASES[0]["expected"]["findings"][1]]
        for mode, status, changes in (
            ("ok", "invalid_reply", {}),
            ("fail", "failed", {}),
            ("stall", "timeout", {"route": {**ROUTE, "max_ms": 250}}),
        ):
            worker.mode = mode
            await policy(**changes)
            for document, findings in ((first, terms), (CASES[1]["input"], [])):
                broken = {"document": "x"} if mode == "ok" else {"findings": []}
                output = await run(200, "PARTIAL_RESULT", broken, document)
                assert (output["status"], output["glossary"]) == (
                    "partial",
                    "yayin-tr@4",
                )
                assert output["findings"] == findings
                assert output["checks"] == {
                    "consistency": {"status": status, "fields": []},
                    "terminology": {"status": "complete", "fields": ["title", "body"]},
                }
                outputs.validate(output)
        worker.mode = "ok"
        await policy()
        row = await db.fetchrow(
            """SELECT state, decision, source_refs FROM capability_runs
               WHERE capability=$1 ORDER BY finished_at DESC LIMIT 1""",
            GRANT,
        )
        assert tuple(row) == (
            "success",
            "PARTIAL_RESULT",
            [f"document@{CASES[1]['input']['document_revision']}", "yayin-tr@4"],
        )

        # Another workspace has no part in this glossary. Its own one stays its own.
        await policy(tenant="fallback")
        output = await run(200, "FINDINGS_REPORTED", good, tenant="fallback")
        assert output["glossary"] is None and len(output["findings"]) == 1
        assert await admin.ready(1, tenant="fallback") == "yayin-tr@1"
        await admin.select("yayin-tr@1", tenant="fallback")
        output = await run(200, "FINDINGS_REPORTED", good, tenant="fallback")
        assert output["findings"][1]["source"] == "yayin-tr@1/T01"
        output = await run(200, "FINDINGS_REPORTED", good)
        assert output["findings"][1]["source"] == "yayin-tr@4/T01"

        # Version 0.1.0 has no terminology, whatever the workspace selected.
        await patch_policy(db, "normal", **policy_patch())
        worker.raw = json.dumps(good, ensure_ascii=False)
        response = await client.post(
            PATH + "/run",
            headers={"Authorization": "Bearer " + keys["normal"]},
            json={"version": "0.1.0", "locale": "tr", "input": first},
        )
        assert "glossary" not in response.json()["output"]
    return observations


async def evaluation(service, keys, worker):
    """The administrator's evaluation uses its own glossary, never one of a workspace."""
    _, url, _, _ = service
    base = f"/v1/admin/playground/capabilities/{NAME}"
    case = CASES[0]
    async with ContractClient(
        base_url=url,
        timeout=8,
        trust_env=False,
        headers={"Authorization": "Bearer " + keys["admin"]},
    ) as client:
        admin = Glossaries(client, keys)
        await admin.ready(1)
        await admin.select("yayin-tr@1", required=True)
        preview = (await client.get(f"{base}/versions/{VERSION}")).json()
        assert [t["model"] for t in preview["targets"] if t["allowed"]] == [MODEL]

        async def run(status, answer):
            worker.replies = {MODEL: answer}
            before = len(worker.payloads)
            response = await client.post(
                base + "/run",
                json={
                    "model": MODEL,
                    "run": {"version": VERSION, "locale": "tr", "input": case["input"]},
                },
            )
            assert response.status_code == status, response.text[:300]
            return response.json(), len(worker.payloads) - before

        # A stored comparison needs its own pin, even with a workspace glossary.
        sets = (await client.get("/v1/admin/evaluations/sets")).json()["sets"]
        assert [item["capability_versions"] for item in sets] == [["0.1.0", VERSION]]
        before = len(worker.payloads)
        started = await client.post(
            "/v1/admin/evaluations/runs",
            json={
                "set_id": sets[0]["id"],
                "set_version": sets[0]["version"],
                "capability_version": VERSION,
                "models": [MODEL],
                "repeats": 1,
            },
        )
        assert started.status_code == 422, started.text[:300]
        assert started.json()["detail"]["error"]["code"] == "INVALID_REQUEST"
        assert len(worker.payloads) == before

        answer = completed(MODEL)
        answer["output"] = json.dumps(reply(case["expected"]), ensure_ascii=False)
        value, calls = await run(200, answer)
        assert value["result"]["output"]["glossary"] is None and calls == 1
        await admin.select(None, required=True, tenant=PLAYGROUND)
        value, calls = await run(409, answer)
        assert value["detail"]["error"]["code"] == "GLOSSARY_REQUIRED" and not calls
        assert await admin.ready(4, tenant=PLAYGROUND) == "yayin-tr@4"
        await admin.select("yayin-tr@4", required=True, tenant=PLAYGROUND)
        value, calls = await run(200, answer)
        assert value["result"]["output"] == case["expected"] and calls == 1
        # A comparison must show the failure of the model, not half a report.
        for broken, code in (
            ({"status": "failed", "error": HIDDEN}, "INFERENCE_FAILED"),
            ({**answer, "output": HIDDEN}, "SCHEMA_VALIDATION_FAILED"),
        ):
            value, calls = await run(502, broken)
            assert value["detail"]["error"]["code"] == code and calls == 1


async def served(worker, check, **options):
    server = await asyncio.start_server(worker.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server, gateways(port, cloud_port=port, **options) as (roles, keys, _):
        return [await check(roles[role], keys) for role in ROLES]


async def main():
    worker = ProofreadWorker()
    await served(worker, administration)
    assert not worker.payloads
    left, right = await served(worker, lambda role, keys: exercise(role, keys, worker))
    assert left == right
    judge = EvaluateWorker()
    await served(judge, lambda role, keys: evaluation(role, keys, judge))
    print(f"glossary: administration, evaluation and {len(left)} runs OK")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    asyncio.run(main())
