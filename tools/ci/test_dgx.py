"""Check the development path without SSH or Docker. The device side needs Linux."""

import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import patch

from tools.ci.python_images import ROOT, matrices


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / f"tools/dev/{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


dgx = load("dgx")
BUILDS = {b["name"]: b for b in matrices(ROOT / "workers")[1]}


class ClientTests(unittest.TestCase):
    def test_snapshot_includes_local_files_but_never_ignored_ones(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            tree = Path(folder)

            def git(*args: str) -> str:
                return subprocess.run(
                    ["git", "-c", "user.name=t", "-c", "user.email=t@example.test"]
                    + ["-c", "commit.gpgsign=false", "-c", "core.hooksPath=", *args],
                    cwd=tree,
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout.strip()

            git("init", "-q")
            (tree / ".gitignore").write_text(".env\n")
            (tree / "a.txt").write_text("one\n")
            git("add", ".")
            git("commit", "-qm", "first")
            commit, clean, files = dgx.snapshot(tree)
            self.assertEqual(files, [])
            self.assertEqual(clean, git("rev-parse", "HEAD^{tree}"))
            (tree / "a.txt").write_text("two\n")
            (tree / "new.txt").write_text("new\n")
            (tree / ".env").write_text("KEY=synthetic\n")
            before = git("status", "--porcelain")
            commit, content, files = dgx.snapshot(tree)
            self.assertEqual(files, ["a.txt", "new.txt"])
            # The developer's index is not touched.
            self.assertEqual(git("status", "--porcelain"), before)
            changes = dgx.differences(tree, commit, content)
            self.assertEqual([c["path"] for c in changes], ["a.txt", "new.txt"])
            self.assertIsNone(changes[1]["old"])
            with self.assertRaisesRegex(dgx.DevError, "git fetch"):
                dgx.differences(tree, "0" * 39 + "1", content)

    def test_site_file_is_private_and_complete(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            valid = {"host": "u@host.example", "stage": "stage", "project": "test"}
            file = Path(folder) / "dgx.json"
            with patch.object(dgx, "SITES", Path(folder)):
                file.write_text(json.dumps(valid))
                self.assertEqual(dgx.read_site("dgx")["folder"], "babilus-dev")
                for broken in (
                    {"host": "u@host.example"},
                    valid | {"password": "synthetic"},
                    valid | {"host": "-oProxyCommand=x"},
                ):
                    file.write_text(json.dumps(broken))
                    with self.assertRaises(dgx.DevError):
                        dgx.read_site("dgx")
                for name in ("other", "../dgx"):
                    with self.assertRaises(dgx.DevError):
                        dgx.read_site(name)


@unittest.skipIf(os.name == "nt", "The device side runs on Linux")
class DeviceTests(unittest.TestCase):
    remote: Any

    @classmethod
    def setUpClass(cls) -> None:
        cls.remote = load("dgx_remote")

    def affected(self, path: str) -> set[str]:
        return {
            role
            for role, recipe in BUILDS.items()
            if self.remote.image_input(role, recipe, ROOT)(path)
        }

    def test_only_services_with_changed_inputs_are_built(self) -> None:
        rust = {"gateway", "job-consumer"}
        for path, roles in {
            "apps/console/src/App.tsx": {"console"},
            "brand/babilus-kurumsal-kimlik-kilavuzu.pdf": set(),
            "brand/6-dijital/babilus-renkler.css": {"console"},
            "apps/console/nginx.conf": {"console"},
            "apps/ops-console/src/index.html": {"ops-console"},
            "packages/babilus-runtime/src/runtime.rs": rust,
            "database/migrations/001_audit_actor.sql": rust,
            "apps/gateway/src/main.rs": {"gateway"},
            "apps/job-consumer/src/main.rs": {"job-consumer"},
            "workers/ocr/src/main.py": {"ocr"},
            "workers/ocr/tests/test_api.py": set(),
            "docs/README.md": set(),
            "apps/console/.env.local": set(),
        }.items():
            with self.subTest(path):
                found = self.affected(path) - {"postgres", "valkey", "training"}
                self.assertEqual(found, roles)
        shared = self.affected("packages/babilus-shared/src/babilus_shared/remote.py")
        self.assertLessEqual({"llm", "vlm", "face", "ocr", "tts"}, shared)
        self.assertFalse(shared & {"console", *rust})

    def test_development_images_never_look_like_a_release(self) -> None:
        tags = {
            "console": ("babilus-dev/test-console:abc-local-1", "1"),
            "gateway": ("babilus-dev/test-gateway:abc-local-2", "2"),
        }
        spec = self.remote.bake(
            ROOT, BUILDS, tags, "abc with local changes", "test", "linux/arm64"
        )
        for role, (tag, _) in tags.items():
            target = spec["target"][role]
            self.assertEqual(target["tags"], [tag])
            self.assertEqual(target["output"], ["type=docker"])
            self.assertEqual(target["labels"][self.remote.MARK], "true")
        self.assertEqual(spec["group"]["default"]["targets"], ["console", "gateway"])
        self.assertIn("Not a release", spec["target"]["console"]["dockerfile-inline"])
        self.assertIn("Not a release", self.remote.banner("abc"))

    def site(self, ledger: list[tuple[str, str, str]]) -> SimpleNamespace:
        return SimpleNamespace(ledger=lambda: ledger)

    def test_missing_and_foreign_migrations(self) -> None:
        names = sorted(p.name for p in (ROOT / "database/migrations").glob("*.sql"))
        present: list[tuple[str, str, str]] = []
        self.assertEqual(
            self.remote.pending_migrations(self.site(present), ROOT), names
        )
        foreign = [("1", names[0], "0" * 64)]
        with self.assertRaisesRegex(self.remote.DevError, "Nothing changed"):
            self.remote.pending_migrations(self.site(foreign), ROOT)

    def test_config_keeps_site_edits_and_refuses_conflicts(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            live, root = base / "live", base / "source"
            for path in (live / "models", root / "config/models", base / "work"):
                path.mkdir(parents=True)
            (live / "models/routing.yaml").write_text("site edit\n")
            (live / "library.yaml").write_text("old\n")
            (root / "config/library.yaml").write_text("new\n")
            site = SimpleNamespace(
                folder=base / "work", released=lambda _: ("image", str(live))
            )
            (base / "work/config").mkdir()

            def change(path: str, old: str, new: str) -> dict[str, str]:
                blob = self.remote.blob
                return {
                    "path": path,
                    "old": blob(old.encode()),
                    "new": blob(new.encode()),
                }

            changes = [change("config/library.yaml", "old\n", "new\n")]
            target, names = self.remote.config_folder(site, root, changes)
            self.assertEqual(names, ["library.yaml"])
            copy = Path(target)
            self.assertEqual((copy / "library.yaml").read_text(), "new\n")
            self.assertEqual((copy / "models/routing.yaml").read_text(), "site edit\n")
            # The site's own folder never changes.
            self.assertEqual((live / "library.yaml").read_text(), "old\n")
            self.assertEqual(self.remote.edited_config(target), [])
            (copy / "models/routing.yaml").write_text("saved in the console\n")
            self.assertEqual(self.remote.edited_config(target), ["models/routing.yaml"])
            conflict = [change("config/models/routing.yaml", "release\n", "mine\n")]
            with self.assertRaisesRegex(self.remote.DevError, "own version"):
                self.remote.config_folder(site, root, conflict)

    def test_failed_replacement_starts_the_previous_images(self) -> None:
        remote = self.remote
        calls: list[Any] = []

        def replace(_: Any, services: list[str], override: Any, **__: Any) -> None:
            calls.append((services, override))
            if len(calls) == 1:
                raise remote.DevError("console is unhealthy")

        released = {"image": "release@sha256:1", "config": None, "development": False}
        with tempfile.TemporaryDirectory() as folder:
            run = "20260101T000000"
            source = Path(folder) / "src" / run
            source.mkdir(parents=True)
            site = SimpleNamespace(
                folder=Path(folder),
                project="test",
                state={},
                plan=SimpleNamespace(
                    profile=SimpleNamespace(
                        platform="linux/arm64", roles={"console": "console"}
                    )
                ),
                running=lambda: {"console": released},
                verify=lambda _: None,
                released=lambda _: ("release@sha256:1", None),
                expected=lambda s, o: (
                    o["services"].get(s, {}).get("image", "release@sha256:1"),
                    None,
                ),
                ready=lambda: True,
            )
            request = {
                "run": run,
                "source": "abc",
                "tag": "abc",
                "migrate": False,
                "changes": [{"path": "apps/console/x.ts", "old": None, "new": "1"}],
            }
            with (
                patch.object(remote.platform, "machine", return_value="aarch64"),
                patch.object(remote, "pending_migrations", return_value=[]),
                patch.object(
                    remote.runpy,
                    "run_path",
                    return_value={"matrices": lambda _: ([], list(BUILDS.values()))},
                ),
                patch.object(remote, "image_input", return_value=lambda _: True),
                patch.object(remote, "build"),
                patch.object(remote, "failure_log"),
                patch.object(remote, "replace", side_effect=replace),
                self.assertRaisesRegex(remote.DevError, "previous images"),
            ):
                remote.up(site, request)
        self.assertEqual(calls[1], (["console"], {"services": {}}))
        # A failed run is not recorded as the running state.
        self.assertEqual(site.state, {})


if __name__ == "__main__":
    unittest.main()
