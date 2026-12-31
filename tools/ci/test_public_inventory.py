"""Exercise source publication checks against disposable Git revisions. Nothing is exported."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.release import public_inventory as audit


class PublicInventoryTests(unittest.TestCase):
    def test_authenticated_example_stays_outside_the_offline_set(self) -> None:
        entry = audit.Entry("100644", "0" * 40, 10)
        for path, group in (
            ("examples/python/report_outcome.py", "operations"),
            ("examples/quickstart/README.en.md", "documentation"),
            ("examples/python/unknown.py", "unreviewed"),
            ("packages/publikit/ui/src/index.ts", "code"),
            ("packages/publikit/ui/src/photo.png", "unreviewed"),
            ("brand/4-uygulama-ikonu/favicon.svg", "data"),
            ("brand/unknown.png", "unreviewed"),
            ("brand/.env.local", "private"),
            ("bun.lock", "dependencies"),
        ):
            self.assertEqual(audit.category(path, entry), group)
            self.assertNotIn(path, audit.REVIEW)

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "PATH": os.environ["PATH"],
                    "HOME": str(self.root),
                    "GIT_CONFIG_NOSYSTEM": "1",
                },
                clear=True,
            )
        )
        self.git("init", "-q")
        for name in audit.BRAND_FILES:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((audit.ROOT / name).read_bytes())
        for name in audit.REVIEW | {audit.REGISTRY, *audit.LOCKS, "LICENSE", "NOTICE"}:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((audit.ROOT / name).read_bytes().replace(b"\r\n", b"\n"))
        for name in (
            ".github/workflows/ci.yml",
            ".github/workflows/publish.yml",
            "deploy/install/release.sh",
            "docs/operations/runbook.md",
            "apps/gateway/src/main.rs",
            "tests/fixtures/log.py",
        ):
            self.write(name, "private-sentinel")
        self.commit()

    def git(self, *args: str) -> str:
        return subprocess.check_output(
            [
                "git",
                "-c",
                "user.name=fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "-c",
                "core.autocrlf=false",
                *args,
            ],
            cwd=self.root,
            text=True,
        ).strip()

    def write(self, name: str, content: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def commit(self) -> None:
        self.git("add", "-f", ".")
        self.git("commit", "-qm", "synthetic")

    def check(self, expected: int, *args: str) -> str:
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            patch.object(audit, "ROOT", self.root),
            patch.object(sys, "argv", ["inventory", "--check", *args]),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            self.assertEqual(audit.main(), expected)
        self.assertNotIn("private-sentinel", stdout.getvalue() + stderr.getvalue())
        return stdout.getvalue()

    def test_only_reviewed_examples_are_listed(self) -> None:
        report = json.loads(self.check(0, "--details"))
        self.assertEqual(report["source_commit"], self.git("rev-parse", "HEAD"))
        self.assertEqual(report["tracked"], sum(report["categories"].values()))
        self.assertEqual(report["categories"]["automation"], 2)
        self.assertEqual(report["source_review"], "ready_for_review")
        files = report["reviewed_examples"]
        self.assertEqual(len(files), 90)
        self.assertEqual(
            {f["category"] for f in files}, {"code", "documentation", "data"}
        )
        for item in files:
            self.assertTrue(item["path"].startswith(("capabilities/", "examples/")))
            self.assertRegex(item["sha256"], r"^[a-f0-9]{64}$")
        self.assertIn("zenavif-parse@0.7.1", report["dependencies"]["rust_external"])
        self.assertEqual(
            report["declared_model_licenses"]["sdxl-editorial-v1"], "openrail++"
        )
        compact = json.loads(self.check(0))
        self.assertEqual(compact["reviewed_examples"], len(files))
        self.assertEqual(
            compact["dependencies"]["python_external"],
            len(report["dependencies"]["python_external"]),
        )

    def test_pillow_source_requires_reviewed_archive_and_hash(self) -> None:
        locks = {name: (self.root / name).read_bytes() for name in audit.LOCKS}
        self.assertIn(
            "pillow@13.1.0.dev0", audit.dependencies(locks)["python_external"]
        )
        for pin in (audit.PILLOW_FIX, audit.PILLOW_HASH):
            with (
                self.subTest(pin=pin),
                self.assertRaisesRegex(ValueError, "Unreviewed"),
            ):
                modified = locks["uv.lock"].replace(pin.encode(), b"unreviewed")
                audit.dependencies({**locks, "uv.lock": modified})

    def test_brand_replacement_requires_review(self) -> None:
        self.write("brand/4-uygulama-ikonu/favicon.svg", "<svg/>")
        self.commit()
        self.assertIn("brand", audit.inventory(self.root)["review_issues"])

    def test_missing_notice_blocks_source_review(self) -> None:
        self.git("rm", "NOTICE")
        self.commit()
        report = json.loads(self.check(1))
        self.assertIn("attribution", report["review_issues"])

    def test_local_files_block_source_review(self) -> None:
        for path in (
            "deploy/.job-keys.env",
            "deploy/.console-keys.env",
            "tools/release.env",
            "config/tenants/site.yaml",
            "docs/archive/results.json",
            "deploy/.env",
            "tools/secret.pem",
        ):
            self.write(path, "private-sentinel")
        self.commit()
        report = json.loads(self.check(1, "--details"))
        self.assertEqual(report["categories"]["private"], 7)
        self.assertEqual(report["source_review"], "blocked")
        self.assertFalse(report["reviewed_examples"])

    def test_only_committed_bytes_count_and_changed_input_closes_preview(self) -> None:
        before = self.check(0, "--details")
        self.write(
            "capabilities/legal/clauses/examples/input.json",
            '{"text":"private-sentinel"}',
        )
        self.write(".env", "private-sentinel")
        self.git("add", "capabilities")
        self.assertEqual(before, self.check(0, "--details"))
        self.git("commit", "-qm", "changed example")
        changed = json.loads(self.check(1, "--details"))
        self.assertEqual(changed["review_issues"], ["capabilities/legal/clauses"])
        self.assertFalse(changed["reviewed_examples"])

    def test_new_records_and_unclassified_paths_do_not_enter_the_manifest(self) -> None:
        self.write("capabilities/legal/clauses/examples/extra.json", "private-sentinel")
        self.write("recordings/private-sentinel.wav", "private-sentinel")
        self.commit()
        report = json.loads(self.check(1, "--details"))
        self.assertEqual(report["categories"]["unreviewed"], 2)
        self.assertFalse(report["reviewed_examples"])

    def test_symlink_and_executable_with_an_expected_blob_are_rejected(self) -> None:
        path = audit.READERS[0]
        oid = self.git("rev-parse", "HEAD:" + path)
        for mode in ("120000", "100755"):
            self.git("update-index", "--cacheinfo", f"{mode},{oid},{path}")
            self.git("commit", "-qm", "mode change")
            report = json.loads(self.check(1, "--details"))
            self.assertIn("readers", report["review_issues"])
            self.assertFalse(report["reviewed_examples"])

    def test_missing_rights_or_private_index_is_not_printed(self) -> None:
        for name, content in (
            (
                audit.REGISTRY,
                "registry:\n  private-sentinel:\n    commercial_ok: true\n",
            ),
            (
                "uv.lock",
                '[[package]]\nname="example"\nversion="1"\nsource={registry="private-sentinel"}\n',
            ),
        ):
            self.write(name, content)
            self.commit()
            self.assertEqual(self.check(1, "--details"), "")
            self.git("restore", "--source=HEAD^", "--", name)
