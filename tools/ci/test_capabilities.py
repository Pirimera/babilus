"""Exercise the offline loader against the review set and disposable synthetic edits."""

import contextlib
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from jsonschema import Draft202012Validator  # type: ignore[import-untyped]

from tools.diagnostics import score_brief
from tools.lib import capability_packs as reader
from tools.lib import runtime_packs
from tools.release import public_inventory

ROOT = Path(__file__).resolve().parents[2]
BRIEF = ROOT / "capabilities/publishing/brief"
PROOFREAD = ROOT / "capabilities/publishing/proofread"
GLOSSARY = ROOT / "capabilities/publishing/proofread-0.2.0"
NEW_PACKS = ROOT / "tests/fixtures/runtime_packs.json"


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


class BriefReview(unittest.TestCase):
    def test_correct_reference_does_not_make_a_false_date_supported(self) -> None:
        output = load_json(BRIEF / "examples/output.json")
        original = score_brief.template("PUB-01", output)
        review = {
            **original,
            "claims": {"1": "supported"},
            "status_correct": True,
            "missing_correct": True,
        }
        self.assertFalse(score_brief.score(original, review)["blocked"])
        output["items"][0]["claim"] = "Atölye 8 Mayıs'ta açılacak."
        self.assertEqual(output["items"][0]["evidence"], ["duzeltme@2"])
        changed = score_brief.template("PUB-01", output)
        with self.assertRaises(ValueError):
            score_brief.score(changed, review)
        for verdict in (
            "superseded_fact",
            "invented_quote",
            "unsupported_claim",
            "wrong_source_version",
        ):
            judgment = {
                **review,
                **changed,
                "claims": {"1": verdict},
                "status_correct": True,
                "missing_correct": True,
            }
            report = score_brief.score(changed, judgment)
            self.assertEqual(report["critical_failures"], {"1": verdict})
            self.assertEqual(report["supported_claims"], 0)
            self.assertTrue(report["blocked"])
        output["items"][0]["evidence"] = ["duzeltme@1"]
        with self.assertRaises(ValueError):
            score_brief.template("PUB-01", output)

    def test_requires_each_claim_and_both_judgments_even_when_abstaining(self) -> None:
        pack = reader.load_pack(BRIEF)
        output = pack.evaluation_case("PUB-02")["expected"]
        output["items"] *= 2
        form = score_brief.template("PUB-02", output)
        review = {
            **form,
            "claims": {"1": "supported", "2": "unsupported_claim"},
            "status_correct": True,
            "missing_correct": True,
        }
        self.assertTrue(score_brief.score(form, review)["blocked"])
        for delta in (
            {"claims": {"1": "supported"}},
            {"claims": {"1": "supported", "2": "yes"}},
            {"case_id": "PUB-01"},
            {"missing_correct": 1},
            {"status_correct": None},
        ):
            with self.assertRaises(ValueError):
                score_brief.score(form, {**review, **delta})
        form = score_brief.template(
            "PUB-03", pack.evaluation_case("PUB-03")["expected"]
        )
        self.assertEqual(form["claims"], {})
        with self.assertRaises(ValueError):
            score_brief.score(form, form)
        self.assertTrue(
            score_brief.score(
                form, {**form, "status_correct": True, "missing_correct": False}
            )["blocked"]
        )
        with self.assertRaises(ValueError):
            score_brief.template("unknown", output)


class CapabilityExamples(unittest.TestCase):
    def test_only_pinned_packs_reach_the_runtime(self) -> None:
        registry = runtime_packs.compile_registry()
        self.assertEqual(load_json(runtime_packs.TARGET), registry)
        self.assertEqual(
            list(registry),
            [
                "capability.legal.clauses@0.1.0",
                "capability.publishing.brief@0.1.0",
                "capability.publishing.proofread@0.1.0",
                "capability.publishing.proofread@0.2.0",
            ],
        )
        modes = {
            key: entry["detail"]["capability"]["modes"]
            for key, entry in registry.items()
        }
        self.assertEqual(
            [key for key, value in modes.items() if "job" in value],
            [
                "capability.publishing.proofread@0.1.0",
                "capability.publishing.proofread@0.2.0",
            ],
        )
        with (
            patch.dict(runtime_packs.PINNED, {("publishing.brief", "0.1.0"): "0" * 64}),
            self.assertRaises(reader.PackError),
        ):
            runtime_packs.compile_registry()

    def test_new_packs_compile_to_the_fixture_that_the_runtime_executes(self) -> None:
        """The Rust capability tests run this output without any code for either pack."""
        with tempfile.TemporaryDirectory() as temp:
            document = compile_new_packs(Path(temp))
        self.assertEqual(
            load_json(NEW_PACKS),
            document,
            "run python -m tools.ci.test_capabilities --write-fixture",
        )

    def test_packs(self) -> None:
        folders = reader.repository_packs()
        self.assertEqual(reader.FILES, set(public_inventory.PACK_FILES))
        catalog = reader.load_catalog(folders)
        self.assertEqual(len(catalog), len(folders))
        self.assertEqual(list(catalog), sorted(catalog))
        for folder in folders:
            with self.subTest(pack=folder.name):
                pack = reader.load_pack(folder)
                task = folder.name.removesuffix(f"-{pack.version}")
                key = f"{folder.parent.name}.{task}", pack.version
                self.assertEqual(pack, catalog[key])
                reviewed = public_inventory.PACKS.get(
                    folder.relative_to(ROOT).as_posix()
                )
                if reviewed is not None:
                    self.assertEqual(pack.digest, reviewed)
                for locale in ("tr", "en"):
                    self.assertEqual(
                        pack.prompt(locale),
                        (folder / f"prompts/{locale}.md").read_text(encoding="utf-8"),
                    )
                self.check_examples(folder, pack)

    def check_examples(self, folder: Path, pack: reader.EvidencePack) -> None:
        cases = [
            json.loads(line)
            for line in (folder / "eval/cases.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        self.assertGreaterEqual(len(cases), 4)
        findings = pack.behavior != reader.EVIDENCE
        self.assertEqual(
            load_json(folder / "examples/input.json"),
            cases[0]["input"] if findings else {"sources": cases[0]["sources"]},
        )
        self.assertEqual(
            load_json(folder / "examples/output.json"), cases[0]["expected"]
        )
        guide = ROOT / "docs/capabilities" / (folder.parent.name + ".md")
        documented = re.findall(
            r"```json\s+(.*?)\s+```", guide.read_text(encoding="utf-8"), re.DOTALL
        )
        self.assertIn(cases[:2], [json.loads(block) for block in documented])
        inputs = Draft202012Validator(pack.schema("input"))
        outputs = Draft202012Validator(pack.schema("output"))
        self.assertFalse(inputs.is_valid(cases[0]))
        self.assertFalse(
            outputs.is_valid({"status": "draft", "items": [], "missing": []})
        )


def compile_new_packs(root: Path) -> Any:
    """Add one pack per supported behaviour using files, a pin and nothing else."""
    (root / "contracts").mkdir()
    shutil.copy(ROOT / "contracts/openapi.yaml", root / "contracts")
    pins = {}
    for source, name, version, edits in (
        (BRIEF, "support.ticket_brief", "0.1.0", {}),
        (
            PROOFREAD,
            "support.reply_check",
            "0.2.0",
            {
                "- consistency": "- dates",
                "- meaning_conflict": "- date_mismatch",
                "- review\n": "- review\n  - suggest\n",
                "min_spans: 2": "min_spans: 1",
            },
        ),
    ):
        folder = root / "capabilities" / name.replace(".", "/")
        shutil.copytree(source, folder)
        manifest = folder / "capability.yaml"
        text = manifest.read_text(encoding="utf-8")
        old = reader.load_pack(source)
        for before, after in {
            old.capability_id: name,
            f"version: {old.version}": f"version: {version}",
            **edits,
        }.items():
            text = text.replace(before, after)
        manifest.write_text(text, encoding="utf-8")
        if edits:
            path = folder / "schemas/output.json"
            schema = load_json(path)
            checks = schema["properties"]["checks"]
            checks["required"] = ["dates"]
            checks["properties"] = {"dates": checks["properties"].pop("consistency")}
            fields = schema["properties"]["findings"]["items"]["properties"]
            fields["kind"]["enum"] = ["date_mismatch"]
            fields["action"]["enum"] = ["review", "suggest"]
            fields["spans"]["minItems"] = 1
            path.write_text(json.dumps(schema), encoding="utf-8")
            for example in ("examples/output.json", "eval/cases.jsonl"):
                path = folder / example
                text = path.read_text(encoding="utf-8")
                path.write_text(
                    text.replace("consistency", "dates").replace(
                        "meaning_conflict", "date_mismatch"
                    ),
                    encoding="utf-8",
                )
        pins[name, version] = reader.load_pack(folder).digest
    with (
        patch.object(runtime_packs, "PINNED", pins),
        patch.object(runtime_packs, "QUEUED", {("support.reply_check", "0.2.0")}),
    ):
        return runtime_packs.compile_registry(root)


class FindingPackTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = shutil.copytree(PROOFREAD, Path(temp.name) / "copy")

    def test_examples_must_point_at_the_document(self) -> None:
        path = self.folder / "examples/output.json"
        report = load_json(path)
        for field, value in (("start", 5), ("end", 15), ("text", "13 Mayıs")):
            changed = json.loads(json.dumps(report))
            changed["findings"][0]["spans"][0][field] = value
            path.write_text(json.dumps(changed), encoding="utf-8")
            with self.assertRaisesRegex(reader.PackError, "span differs"):
                reader.load_pack(self.folder)
        for changed in (
            {**report, "document_revision": "8"},
            {
                **report,
                "checks": {"consistency": {"status": "complete", "fields": ["body"]}},
            },
        ):
            path.write_text(json.dumps(changed), encoding="utf-8")
            with self.assertRaisesRegex(reader.PackError, "does not match"):
                reader.load_pack(self.folder)

    def test_manifest_cannot_claim_unsupported_results(self) -> None:
        path = self.folder / "capability.yaml"
        spec = path.read_text(encoding="utf-8")
        for old, new in (
            ("behavior: document_findings", "behavior: rewrite"),
            ("- consistency", "- terminology"),
            ("requires_source_refs: false", "requires_source_refs: true"),
            ("local_only: true", "local_only: false"),
            ("  min_spans: 2\n", "  min_spans: 2\n  hook: run.py\n"),
            ("- false_conflict", "- unsupported_claim"),
        ):
            with self.subTest(change=new), self.assertRaises(reader.PackError):
                self.assertIn(old, spec)
                path.write_text(spec.replace(old, new), encoding="utf-8")
                reader.load_pack(self.folder)

    def test_terminology_must_match_the_glossary_of_its_case(self) -> None:
        folder = shutil.copytree(GLOSSARY, self.folder.with_name("glossary"))
        reader.load_pack(folder)
        path = folder / "eval/cases.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines()
        first = json.loads(lines[0])
        report = first["expected"]
        term = report["findings"][-1]
        self.assertEqual(term["source"], "yayin-tr@4/T01")
        partial = {"consistency": {"status": "timeout", "fields": []}}
        for changed in (
            {**first, "glossary": None},
            {**first, "glossary": {**first["glossary"], "glossary": "yayin-tr@5"}},
            {k: v for k, v in first.items() if k != "glossary"},
            {**first, "expected": {**report, "glossary": None}},
            {**first, "expected": {**report, "status": "partial"}},
            {**first, "expected": {**report, "checks": report["checks"] | partial}},
            *(
                {**first, "expected": {**report, "findings": [{**term, **edit}]}}
                for edit in (
                    {"source": "yayin-tr@4/T02"},
                    {"preferred": "köprü"},
                    {"replacement": None},
                    {"action": "review"},
                    {"review_reason": "inflected_form"},
                )
            ),
        ):
            path.write_text(
                "\n".join([json.dumps(changed), *lines[1:]]), encoding="utf-8"
            )
            with self.assertRaises(reader.PackError):
                reader.load_pack(folder)

    def test_source_review_tools_refuse_a_findings_pack(self) -> None:
        output = load_json(PROOFREAD / "examples/output.json")
        with self.assertRaisesRegex(ValueError, "source-cited"):
            score_brief.template("PRF-01", output, "publishing.proofread")


class PackLoaderTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = shutil.copytree(BRIEF, Path(temp.name) / "copy", symlinks=True)
        self.manifest = self.folder / "capability.yaml"
        self.schema = self.folder / "schemas/input.json"

    def test_independent_versions_and_no_silent_override(self) -> None:
        with self.assertRaisesRegex(reader.PackError, "duplicate capability"):
            reader.load_catalog([BRIEF, self.folder])
        (self.folder / "prompts/tr.md").write_text("changed", encoding="utf-8")
        with self.assertRaisesRegex(reader.PackError, "duplicate capability"):
            reader.load_catalog([self.folder, BRIEF])
        spec = self.manifest.read_text(encoding="utf-8")
        self.manifest.write_text(spec.replace("0.1.0", "0.1.1"), encoding="utf-8")
        catalog = reader.load_catalog([self.folder, BRIEF])
        self.assertEqual(
            list(catalog),
            [("publishing.brief", "0.1.0"), ("publishing.brief", "0.1.1")],
        )
        self.assertEqual(catalog["publishing.brief", "0.1.1"].prompt("tr"), "changed")

    def test_first_major_and_data_only_manifest(self) -> None:
        spec = self.manifest.read_text(encoding="utf-8").replace("0.1.0", "1.0.0")
        self.manifest.write_text(spec, encoding="utf-8")
        self.assertEqual(reader.load_pack(self.folder).version, "1.0.0")
        for invalid in (
            spec + "callback_url: https://example.invalid\n",
            spec.replace(
                "title: Kaynak gösteren editoryal özet", "title: &label experimental"
            ).replace("stage: experimental", "stage: *label"),
            spec.replace("stage: experimental", "stage: !custom experimental"),
        ):
            self.manifest.write_text(invalid, encoding="utf-8")
            with self.assertRaises(reader.PackError):
                reader.load_pack(self.folder)

    def test_limits_reference_expansion_before_validation(self) -> None:
        doc = load_json(self.schema)
        doc["$defs"] = {"text": {"description": "x" * 1024}}
        doc["allOf"] = [{"$ref": "#/$defs/text"}] * 1024
        self.schema.write_text(json.dumps(doc), encoding="utf-8")
        with self.assertRaisesRegex(reader.PackError, "oversized"):
            reader.load_pack(self.folder)

    def test_snapshot_pins_contents_and_never_falls_back(self) -> None:
        pack = reader.load_pack(self.folder)
        prompt = self.folder / "prompts/en.md"
        prompt.write_bytes(
            prompt.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        )
        self.assertEqual(reader.load_pack(self.folder).digest, pack.digest)
        prompt.write_text("revised", encoding="utf-8")
        self.assertNotEqual(reader.load_pack(self.folder).digest, pack.digest)
        self.assertNotEqual(pack.prompt("en"), "revised")
        with self.assertRaises(reader.PackError):
            pack.prompt("en-GB")
        self.schema.unlink()
        pack.schema("input").clear()
        self.assertEqual(pack.schema("input")["type"], "object")
        pack.manifest["controls"]["human_review"] = "none"
        self.assertEqual(pack.manifest["controls"]["human_review"], "required")

    def test_invalid_manifest_versions_permissions_and_locales(self) -> None:
        spec = self.manifest.read_text(encoding="utf-8")
        for old, new in (
            ("format_version: 1", "format_version: 2"),
            ("format_version: 1", "format_version: true"),
            ("0.1.0", "2.0.0"),
            ("0.1.0", "0.01.0"),
            ("0.1.0", "0.1.0\nversion: 0.1.0"),
            ("publishing.brief", "../brief"),
            ("en: prompts/en.md", "en: prompts/tr.md"),
            ("en: prompts/en.md", "de: prompts/en.md"),
            ("en: prompts/en.md", "en: prompts/en.md\n  en: prompts/en.md"),
            ("en: prompts/en.md", ""),
            ("external_actions: false", "external_actions: true"),
            ("tools: []", "tools: [send]"),
            ("schemas/input.json", "../other/input.json"),
            ("schemas/input.json", "https://example.invalid/input.json"),
        ):
            with self.subTest(change=new), self.assertRaises(reader.PackError):
                self.assertIn(old, spec)
                self.manifest.write_text(spec.replace(old, new), encoding="utf-8")
                reader.load_pack(self.folder)

    def test_requires_exactly_nonempty_bounded_utf8_files(self) -> None:
        for name in reader.FILES:
            path = self.folder / name
            original = path.read_bytes()
            path.unlink()
            with self.subTest(missing=name), self.assertRaises(reader.PackError):
                reader.load_pack(self.folder)
            path.write_bytes(original)
        for raw in (b" \t\n", b"\xff", b"\0", b"x" * (reader.MAX_BYTES + 1)):
            with self.assertRaises(reader.PackError):
                (self.folder / "prompts/tr.md").write_bytes(raw)
                reader.load_pack(self.folder)

    def test_rejects_extra_code_and_links(self) -> None:
        hook = self.folder / "hook.py"
        hook.write_text("raise AssertionError", encoding="utf-8")
        with self.assertRaises(reader.PackError):
            reader.load_pack(self.folder)
        hook.unlink()
        self.schema.unlink()
        self.schema.symlink_to(BRIEF / "schemas/input.json")
        with self.assertRaises(reader.PackError):
            reader.load_pack(self.folder)
        self.schema.unlink()
        self.schema.write_bytes((BRIEF / "schemas/input.json").read_bytes())
        prompts = self.folder / "prompts"
        prompts.rename(self.folder.parent / "moved")
        prompts.symlink_to(self.folder.parent / "moved", target_is_directory=True)
        with self.assertRaises(reader.PackError):
            reader.load_pack(self.folder)

    def test_resolves_local_and_sibling_pointers_in_memory(self) -> None:
        doc = load_json(self.schema)
        sources = doc["properties"]["sources"]
        doc["$defs"] = {"source": sources["items"]}
        sources["items"] = {"$ref": "#/$defs/source"}
        self.schema.write_text(json.dumps(doc), encoding="utf-8")
        output = self.folder / "schemas/output.json"
        other = load_json(output)
        evidence = other["properties"]["items"]["items"]["properties"]["evidence"]
        evidence["items"] = {"$ref": "input.json#/$defs/source/properties/ref"}
        output.write_text(json.dumps(other), encoding="utf-8")
        pack = reader.load_pack(self.folder)
        for kind in ("input", "output"):
            self.assertNotIn("$ref", json.dumps(pack.schema(kind)))
        actual = pack.schema("output")["properties"]["items"]["items"]["properties"][
            "evidence"
        ]
        self.assertEqual(actual["items"], doc["$defs"]["source"]["properties"]["ref"])

    def test_rejects_hidden_remote_missing_and_cyclic_references_offline(self) -> None:
        doc = load_json(self.schema)
        with (
            patch("socket.getaddrinfo") as dns,
            patch("socket.socket.connect") as connect,
        ):
            for invalid in (
                {"$ref": "https://example.invalid/schema#/value"},
                {"$ref": "file:///tmp/private.json#/value"},
                {"$ref": "../input.json#/$defs/x"},
                {"$ref": "#/$defs/missing"},
                {"$ref": "#/$defs/bad"},
                {"$dynamicRef": "https://example.invalid"},
                {"$recursiveRef": "#"},
                {"$id": "https://example.invalid"},
                {"$schema": "https://example.invalid"},
                {"type": "unknown"},
            ):
                with (
                    self.subTest(fragment=invalid),
                    self.assertRaises(reader.PackError),
                ):
                    doc["$defs"] = {"bad": invalid}
                    self.schema.write_text(json.dumps(doc), encoding="utf-8")
                    reader.load_pack(self.folder)
            dns.assert_not_called()
            connect.assert_not_called()

    def test_validates_examples_and_references_before_returning_catalog(self) -> None:
        output = self.folder / "examples/output.json"
        result = load_json(output)
        result["items"][0]["evidence"] = ["duzeltme@3"]
        output.write_text(json.dumps(result), encoding="utf-8")
        with self.assertRaisesRegex(reader.PackError, "outside input"):
            reader.load_catalog([self.folder])
        output.write_bytes((BRIEF / "examples/output.json").read_bytes())
        cases = self.folder / "eval/cases.jsonl"
        cases.write_bytes(cases.read_bytes() * 2)
        with self.assertRaisesRegex(reader.PackError, "duplicate case"):
            reader.load_pack(self.folder)

    def test_cli_emits_no_partial_catalog_or_invalid_content(self) -> None:
        self.schema.write_text(
            '{"type":"private-marker","type":"object"}', encoding="utf-8"
        )
        out, err = io.StringIO(), io.StringIO()
        with (
            patch("sys.argv", ["reader", str(BRIEF), str(self.folder)]),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            self.assertEqual(reader.main(), 1)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("pack 2", err.getvalue())
        self.assertNotIn("private-marker", err.getvalue())


if __name__ == "__main__":
    if "--write-fixture" in sys.argv:
        with tempfile.TemporaryDirectory() as directory:
            compiled = compile_new_packs(Path(directory))
        NEW_PACKS.write_text(
            json.dumps(compiled, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    else:
        unittest.main()
