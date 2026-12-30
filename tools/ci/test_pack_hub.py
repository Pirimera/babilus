"""Offline Hub checks use synthetic packages and a disposable installation."""

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.dev import pack_hub as hub
from tools.lib import capability_packs as packs
from tools.lib import pack_reviews, runtime_packs


class OfflineHub(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.source = self.directory / "contribution"
        self.review = self.directory / "review"
        self.output = self.directory / "installed"
        self.pack = self.source / "capabilities/support/ticket_brief"
        shutil.copytree(packs.ROOT / "capabilities/publishing/brief", self.pack)
        for name in ("LICENSE", "NOTICE"):
            shutil.copyfile(packs.ROOT / name, self.source / name)
        self.key = "support.ticket_brief@0.1.0"
        manifest = self.pack / "capability.yaml"
        manifest.write_text(
            manifest.read_text(encoding="utf-8").replace(
                "publishing.brief", "support.ticket_brief"
            ),
            encoding="utf-8",
        )

    def approve(self, item: hub.Contribution) -> None:
        hub.submit(self.source, self.key, item.bundle_sha256, self.review, "author")
        for role in ("technical", "domain"):
            pack_reviews.decide(
                self.review,
                item.metadata(),
                role,
                role + "-tester",
                "approve",
                "Synthetic check",
            )

    def cli(self, *args: str | Path, error: str | None = None) -> dict[str, str]:
        out, err = io.StringIO(), io.StringIO()
        with (
            patch("sys.argv", ["hub", *map(str, args)]),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            self.assertEqual(hub.main(), int(error is not None), err.getvalue())
        if error is not None:
            self.assertIn(error, err.getvalue())
            self.assertEqual(out.getvalue(), "")
            return {}
        self.assertEqual(err.getvalue(), "")
        return dict(json.loads(out.getvalue())[0])

    def test_repository_digests_and_both_proofreading_versions(self) -> None:
        catalog = hub.catalog(packs.ROOT)
        self.assertEqual(len(catalog), len(packs.repository_packs()))
        for (name, version), digest in runtime_packs.PINNED.items():
            metadata = catalog[f"{name}@{version}"].metadata()
            self.assertEqual(metadata["sha256"], digest)
            self.assertEqual(metadata["license"], "Apache-2.0")
            self.assertEqual(metadata["version"], version)
        key = "publishing.proofread@0.2.0"
        hub.install(packs.ROOT, key, catalog[key].bundle_sha256, self.output)
        self.assertEqual(
            hub.catalog(self.output)[key].metadata(), catalog[key].metadata()
        )

    def test_share_only_validated_data_without_activation(self) -> None:
        registry = runtime_packs.compile_registry()
        (self.source / "setup.py").write_text("raise RuntimeError()", encoding="utf-8")
        (self.pack / "README.md").chmod(0o755)
        source = hub.catalog(self.source)[self.key]
        with patch("socket.socket", side_effect=AssertionError("network access")):
            self.approve(source)
            hub.install(
                self.source, self.key, source.bundle_sha256, self.output, self.review
            )
            installed = hub.catalog(self.output)[self.key]
        self.assertEqual(source.metadata(), installed.metadata())
        self.assertEqual(
            {
                p.relative_to(self.output).as_posix()
                for p in self.output.rglob("*")
                if p.is_file()
            },
            {"LICENSE", "NOTICE"}
            | {f"capabilities/support/ticket_brief/{name}" for name in packs.FILES},
        )
        for name in ("LICENSE", "NOTICE"):
            self.assertEqual(
                (self.source / name).read_bytes(), (self.output / name).read_bytes()
            )
        self.assertFalse(
            (self.output / "capabilities/support/ticket_brief/README.md").stat().st_mode
            & 0o111
        )
        self.assertEqual(runtime_packs.compile_registry(), registry)
        self.assertNotIn(("support.ticket_brief", "0.1.0"), runtime_packs.PINNED)

    def test_changed_notice_or_pack_requires_another_review(self) -> None:
        before = hub.catalog(self.source)[self.key]
        self.approve(before)
        for path in (self.source / "NOTICE", self.pack / "prompts/tr.md"):
            original = path.read_bytes()
            path.write_bytes(original + b"\nChanged\n")
            with self.assertRaisesRegex(packs.PackError, "digest mismatch"):
                hub.install(
                    self.source,
                    self.key,
                    before.bundle_sha256,
                    self.output,
                    self.review,
                )
            changed = hub.catalog(self.source)[self.key]
            with self.assertRaisesRegex(packs.PackError, "copy does not match"):
                hub.install(
                    self.source,
                    self.key,
                    changed.bundle_sha256,
                    self.output,
                    self.review,
                )
            self.assertFalse(self.output.exists())
            path.write_bytes(original)

    def test_review_survives_a_transfer_between_windows_and_linux(self) -> None:
        reviewed = hub.catalog(self.source)[self.key]
        self.approve(reviewed)
        for path in self.source.rglob("*"):
            if path.is_file():
                data = path.read_bytes().replace(b"\r\n", b"\n")
                path.write_bytes(data.replace(b"\n", b"\r\n"))
        hub.install(
            self.source, self.key, reviewed.bundle_sha256, self.output, self.review
        )
        received = hub.catalog(self.output)[self.key]
        self.assertEqual(received.metadata(), reviewed.metadata())
        for path in self.output.rglob("*"):
            if path.is_file():
                self.assertNotIn(b"\r\n", path.read_bytes())

    def test_unsafe_attribution_and_incorrect_layout(self) -> None:
        license_file = self.source / "LICENSE"
        license_file.write_text("Apache-2.0", encoding="utf-8")
        with self.assertRaisesRegex(packs.PackError, "unsupported license"):
            hub.catalog(self.source)
        license_file.unlink()
        license_file.symlink_to(packs.ROOT / "LICENSE")
        with self.assertRaisesRegex(packs.PackError, "unsafe LICENSE"):
            hub.catalog(self.source)
        license_file.unlink()
        shutil.copyfile(packs.ROOT / "LICENSE", license_file)
        self.pack.rename(self.pack.with_name("different"))
        with self.assertRaisesRegex(packs.PackError, "pack path"):
            hub.catalog(self.source)

    def test_validation_is_atomic_and_never_prints_private_input(self) -> None:
        duplicate = self.pack.with_name("ticket_brief-0.1.0")
        shutil.copytree(self.pack, duplicate)
        with self.assertRaisesRegex(packs.PackError, "duplicate"):
            hub.catalog(self.source)
        (duplicate / "capability.yaml").write_text(
            "private-marker: [", encoding="utf-8"
        )
        out, err = io.StringIO(), io.StringIO()
        with (
            patch("sys.argv", ["hub", "catalog", "--source", str(self.source)]),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            self.assertEqual(hub.main(), 1)
        self.assertEqual(out.getvalue(), "")
        self.assertNotIn("private-marker", err.getvalue())

    def test_no_overwrite_or_partial_publication(self) -> None:
        item = hub.catalog(self.source)[self.key]
        self.approve(item)
        for destination in (
            self.directory,
            self.pack / "child",
            packs.ROOT / "test-install",
            self.review / "child",
        ):
            with self.assertRaises(packs.PackError):
                hub.install(
                    self.source, self.key, item.bundle_sha256, destination, self.review
                )
        with (
            patch.object(Path, "write_bytes", side_effect=OSError("interrupted")),
            self.assertRaises(OSError),
        ):
            hub.install(
                self.source, self.key, item.bundle_sha256, self.output, self.review
            )
        self.assertEqual(set(self.directory.iterdir()), {self.source, self.review})

    def test_cli_requires_the_reviewed_exact_version(self) -> None:
        base = [
            "hub",
            "install",
            "--source",
            str(self.source),
            "--into",
            str(self.output),
        ]
        item = hub.catalog(self.source)[self.key]
        self.approve(item)
        base.extend(
            ["--bundle-sha256", item.bundle_sha256, "--review-dir", str(self.review)]
        )
        out = io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(io.StringIO()),
            patch("sys.argv", [*base, "support.ticket_brief@0.2.0"]),
        ):
            self.assertEqual(hub.main(), 1)
        self.assertFalse(self.output.exists())
        with contextlib.redirect_stdout(out), patch("sys.argv", [*base, self.key]):
            self.assertEqual(hub.main(), 0)
        self.assertEqual(json.loads(out.getvalue()), [item.metadata()])

    def test_external_submission_through_cli_and_installed_copy(self) -> None:
        (self.source / "domain.json").write_text(
            '{"decision":"approve"}', encoding="utf-8"
        )
        original = self.cli("catalog", "--source", self.source)
        version = [self.key, "--bundle-sha256", original["bundle_sha256"]]
        record = [*version, "--review-dir", str(self.review)]
        source = ["--source", str(self.source)]
        copy = [*source, "--into", str(self.output)]
        with patch("socket.socket", side_effect=AssertionError("network access")):
            self.cli("install", *version, *copy, error="requires --review-dir")
            self.assertEqual(
                self.cli("submit", *record, *source, "--contributor", "author"),
                original,
            )
            self.assertFalse((self.review / "domain.json").exists())
            self.cli(
                "submit",
                *record,
                *source,
                "--contributor",
                "author",
                error="already exists",
            )
            self.cli(
                "review",
                *record,
                "--role",
                "technical",
                "--reviewer",
                "tech",
                "--decision",
                "approve",
                "--reason",
                "Schemas and license checked",
            )
            self.cli("verify", *record, error="both technical and domain")
            self.cli("install", *record, *copy, error="both technical and domain")
            self.assertFalse(self.output.exists())
            self.cli(
                "review",
                *record,
                "--role",
                "domain",
                "--reviewer",
                "editor",
                "--decision",
                "approve",
                "--reason",
                "Cases checked against source revisions",
            )
            receipt = self.cli("verify", *record)
            self.assertEqual(receipt["technical"], "approve")
            self.assertEqual(receipt["domain"], "approve")
            self.cli(
                "verify",
                *record,
                "--installed",
                self.review / "bundle",
                error="outside the review",
            )
            self.assertEqual(self.cli("install", *record, *copy), original)
            check = ["verify", *record, "--installed", str(self.output)]
            self.assertEqual(self.cli(*check), {**receipt, "installed": "verified"})
            extra = self.output / "extra.py"
            extra.touch()
            self.cli(*check, error="unexpected files")
            extra.unlink()
            (self.output / "NOTICE").write_text("Changed", encoding="utf-8")
            self.cli(*check, error="copy does not match")

    def test_independence_and_final_rejection(self) -> None:
        item = hub.catalog(self.source)[self.key]
        hub.submit(self.source, self.key, item.bundle_sha256, self.review, "author")

        def decide(role: str, person: str, decision: str = "approve") -> None:
            pack_reviews.decide(
                self.review, item.metadata(), role, person, decision, "Test decision"
            )

        with self.assertRaisesRegex(packs.PackError, "distinct"):
            decide("domain", "author")
        decide("technical", "reviewer")
        with self.assertRaisesRegex(packs.PackError, "distinct"):
            decide("domain", "reviewer")
        decide("domain", "other", "reject")
        with self.assertRaisesRegex(packs.PackError, "closed"):
            decide("domain", "new")
        with self.assertRaisesRegex(packs.PackError, "rejected"):
            hub.install(
                self.source, self.key, item.bundle_sha256, self.output, self.review
            )
        self.assertFalse(self.output.exists())

    def test_decisions_cannot_be_reused_for_another_submission(self) -> None:
        item = hub.catalog(self.source)[self.key]
        self.approve(item)
        other = self.directory / "again"
        hub.submit(self.source, self.key, item.bundle_sha256, other, "author")
        for role in ("domain", "technical"):
            shutil.copyfile(self.review / f"{role}.json", other / f"{role}.json")
        with self.assertRaisesRegex(packs.PackError, "does not match"):
            hub.install(self.source, self.key, item.bundle_sha256, self.output, other)
        with self.assertRaisesRegex(packs.PackError, "outside the source"):
            hub.install(
                self.source,
                self.key,
                item.bundle_sha256,
                self.output,
                self.source / "reviews",
            )
        self.assertFalse(self.output.exists())

    def test_corrupt_unsafe_and_duplicate_records_fail_closed(self) -> None:
        item = hub.catalog(self.source)[self.key]
        self.approve(item)
        decision = self.review / "domain.json"
        original = decision.read_text(encoding="utf-8")
        for data in (
            '{"reviewer":"private-marker",',
            original.replace("{", '{"reviewer":"private-marker",', 1),
            original.replace("domain-tester", "technical-tester"),
            original.replace("approve", "unknown"),
            "x" * 9000,
        ):
            decision.write_text(data, encoding="utf-8")
            with self.assertRaises(packs.PackError) as exc:
                hub.install(
                    self.source, self.key, item.bundle_sha256, self.output, self.review
                )
            self.assertNotIn("private-marker", str(exc.exception))
        decision.unlink()
        decision.symlink_to(self.review / "technical.json")
        with self.assertRaisesRegex(packs.PackError, "unsafe review"):
            hub.install(
                self.source, self.key, item.bundle_sha256, self.output, self.review
            )
        self.assertFalse(self.output.exists())

    def test_invalid_evidence_rejected_before_intake(self) -> None:
        item = hub.catalog(self.source)[self.key]
        example = self.pack / "examples/output.json"
        content = json.loads(example.read_text(encoding="utf-8"))
        content["items"][0]["evidence"] = ["other@9"]
        example.write_text(json.dumps(content), encoding="utf-8")
        with self.assertRaisesRegex(packs.PackError, "evidence outside"):
            hub.submit(self.source, self.key, item.bundle_sha256, self.review, "author")
        self.assertFalse(self.review.exists())
