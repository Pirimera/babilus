"""Exercise CI event boundaries and selection without a runner or live registry."""

import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

import yaml

from tools.ci.python_images import ROOT
from tools.ci.scope import changed_paths, plan
from tools.lib.release import ROLES, repository


def names(matrix: Any) -> set[str]:
    return {row["name"] for row in matrix["include"]} if matrix else set()


def workflow(name: str) -> Any:
    path = ROOT / ".github/workflows" / f"{name}.yml"
    # Preserve "on" as a string.
    return yaml.load(path.read_text(), Loader=yaml.BaseLoader)


class ScopeTests(unittest.TestCase):
    def test_documentation_and_runtime_markdown(self) -> None:
        for mode in ("push", "pr"):
            docs = plan(
                ["README.md", "docs/guide.md", ".agents/skills/a/SKILL.md"], mode
            )
            self.assertFalse(any(docs.values()))
            self.assertTrue(plan(["DEPENDENCIES.md"], mode)["gateway"])
            self.assertTrue(
                plan(["capabilities/legal/clauses/prompts/tr.md"], mode)["gateway"]
            )
            self.assertTrue(
                plan(["packages/babilus-runtime/THIRD_PARTY.md"], mode)["gateway"]
            )

    def test_ci_tests_only_run_lint(self) -> None:
        for mode in ("pr", "push"):
            scope = plan(
                [
                    "tools/ci/test_workflows.py",
                ],
                mode,
            )
            self.assertTrue(scope.pop("code"))
            self.assertFalse(any(scope.values()))

    def test_console_changes_only_check_and_build_the_console(self) -> None:
        for file in (
            "apps/console/src/App.tsx",
            "packages/publikit/ui/src/index.ts",
            "bun.lock",
        ):
            scope = plan([file], "pr")
            self.assertTrue(scope.pop("code") and scope.pop("console"))
            self.assertEqual(names(scope.pop("builds")), {"console"})
            self.assertFalse(any(scope.values()))
        shared = plan(["capabilities/publishing/proofread/eval/cases.jsonl"], "pr")
        self.assertTrue(shared["gateway"] and shared["console"])
        self.assertEqual(names(shared["builds"]), {"console"})
        self.assertTrue(plan(None, "push")["console"])
        self.assertFalse(plan(["workers/ocr/src/main.py"], "push")["console"])

    def test_worker_and_mixed_changes(self) -> None:
        files = ["workers/ocr/src/main.py", "docs/README.md"]
        push = plan(files, "push")
        self.assertEqual(names(push["tests"]), {"ocr"})
        self.assertFalse(push["gateway"])
        self.assertTrue(plan(["workers/llm/src/engine.py"], "push")["gateway"])
        self.assertFalse(push["builds"])
        pr = plan(files + ["apps/ops-console/Dockerfile"], "pr")
        self.assertEqual(names(pr["tests"]), {"ocr"})
        self.assertEqual(names(pr["builds"]), {"ocr", "ops-console"})
        shared = plan(["workers/Dockerfile"], "pr")
        workers = {p.parent.name for p in ROOT.glob("workers/*/pyproject.toml")}
        self.assertEqual(names(shared["builds"]), workers)
        self.assertEqual(
            names(plan(["uv.lock"], "pr")["tests"]), workers | {"training"}
        )

    def test_control_plane_and_store_changes(self) -> None:
        for file in (
            "contracts/openapi.yaml",
            "database/migrations/014.sql",
            "apps/gateway/src/main.rs",
        ):
            pr = plan([file], "pr")
            self.assertTrue(pr["gateway"])
            self.assertFalse(pr["builds"])
            self.assertTrue(pr["rust_images"])
        rust = plan(["packages/babilus-runtime/src/lib.rs"], "pr")
        self.assertTrue(rust["gateway"] and rust["rust_images"])
        self.assertFalse(rust["builds"])
        for store in ("postgres", "valkey"):
            pr = plan([f"deploy/images/{store}/Dockerfile"], "pr")
            self.assertEqual(names(pr["builds"]), {store})
            self.assertTrue(pr["gateway"] and pr["rust_images"])

    def test_release_and_missing_base(self) -> None:
        self.assertIsNone(changed_paths("0" * 40))
        for paths in (None, ["unknown"], [".github/workflows/ci.yml"]):
            self.assertFalse(plan(paths, "push")["builds"])
            self.assertFalse(plan(paths, "push")["rust_images"])
            self.assertEqual(
                names(plan(paths, "pr")["builds"]),
                set(ROLES) - {"gateway", "job-consumer"},
            )
        release = plan(["README.md"], "release")
        self.assertTrue(release["gateway"])
        self.assertEqual(names(release["builds"]), set(ROLES))
        self.assertIn("training", names(release["tests"]))
        self.assertFalse({"gateway", "job-consumer"} & names(release["tests"]))
        builds = release["builds"]
        assert isinstance(builds, dict)
        targets = {
            row["name"]: row["target"] for row in builds["include"] if "target" in row
        }
        self.assertEqual(targets, {"gateway": "gateway", "job-consumer": "consumer"})
        job = workflow("ci")["jobs"]["build-images"]
        self.assertEqual(job["runs-on"], "${{ matrix.runner }}")
        self.assertNotIn("setup-qemu", str(job))
        self.assertIn("python3 -m tools.ci.native_images", str(job))
        self.assertIn(
            "scan-images.sh batch", str(workflow("ci")["jobs"]["scan-images"])
        )

    def test_public_release_has_no_device_access(self) -> None:
        workflows = {p.stem for p in (ROOT / ".github/workflows").glob("*.y*ml")}
        self.assertEqual(workflows, {"ci", "rust-images", "release"})
        for name in workflows:
            self.assertNotIn("self-hosted", str(workflow(name)))
        jobs = workflow("release")["jobs"]
        for job in ("source", "publish-images", "sign-portable", "publish-download"):
            self.assertIn("github.repository == 'Pirimera/babilus'", jobs[job]["if"])
            self.assertIn(
                "github.event.repository.visibility == 'public'", jobs[job]["if"]
            )
        self.assertEqual(
            jobs["publish-images"]["env"]["IMAGE_PREFIX"], "ghcr.io/pirimera/babilus"
        )
        self.assertIn("babilus.pyz.sig", str(jobs["publish-download"]))
        self.assertEqual(jobs["publish-download"]["needs"], "sign-portable")
        self.assertIn("github.ref_type == 'tag'", jobs["publish-download"]["if"])
        self.assertEqual(jobs["sign-portable"]["needs"], "native-startup")
        self.assertNotIn("login-action", str(jobs["native-startup"]))
        self.assertIn("imagetools inspect", str(jobs["native-startup"]))
        self.assertEqual(
            jobs["publish-images"]["env"]["IMAGE_PREFIX"] + "-face", repository("face")
        )

    def test_optional_rescan_skip_does_not_skip_release_gates(self) -> None:
        jobs = workflow("release")["jobs"]
        previous = "publish-images"
        for name in (
            "release-manifest",
            "native-startup",
            "sign-portable",
            "publish-download",
        ):
            self.assertEqual(jobs[name]["needs"], previous)
            self.assertIn(
                f"!cancelled() && needs.{previous}.result == 'success'",
                jobs[name]["if"],
            )
            previous = name

    def test_read_only_checks_and_release(self) -> None:
        ci = workflow("ci")
        self.assertEqual(ci["on"]["push"], {"branches": ["main"]})
        self.assertEqual(ci["on"]["pull_request"], {"branches": ["main"]})
        self.assertEqual(set(workflow("rust-images")["on"]), {"workflow_call"})
        for name in ("ci", "rust-images"):
            checks = workflow(name)
            self.assertEqual(checks["permissions"], {"contents": "read"})
            for job in checks["jobs"].values():
                self.assertNotIn("permissions", job)
                self.assertNotIn("self-hosted", job.get("runs-on", []))
        release = workflow("release")
        self.assertEqual(release["on"]["push"], {"tags": ["v*.*.*"]})
        self.assertEqual(release["jobs"]["checks"]["with"]["release"], "true")
        publish = release["jobs"]["publish-images"]
        self.assertEqual(set(publish["needs"]), {"source", "checks", "rescan"})
        self.assertIn("needs.checks.result == 'success'", publish["if"])
        self.assertIn("needs.rescan.result == 'success'", publish["if"])
        self.assertIn("--preserve-digests", str(publish))
        self.assertNotIn("buildx build", str(publish))
        self.assertEqual(release["jobs"]["rescan"]["permissions"]["packages"], "read")
        self.assertIn("scan-images.sh batch", str(release["jobs"]["rescan"]))
        self.assertEqual(release["jobs"]["native-startup"]["needs"], "release-manifest")


class PublishTests(unittest.TestCase):
    def test_only_complete_matching_fresh_and_reused_indexes_pass(self) -> None:
        steps = workflow("release")["jobs"]["publish-images"]["steps"]
        check = next(step["run"] for step in steps if "run" in step)
        digest = hashlib.sha256(b"fixture").hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skopeo = root / "skopeo"
            skopeo.write_text(
                '#!/bin/bash\nset -eu\ntest "$1 $2" = "inspect --raw"\n'
                'test -d "${3#oci:}"\nprintf fixture\n'
            )
            skopeo.chmod(0o700)
            checked = root / "checked"
            for role in ROLES:
                folder = checked / role
                folder.mkdir(parents=True)
                if role != "face":
                    (folder / "layout").mkdir()
                (folder / "index.sha256").write_text(digest)
            env = dict(
                os.environ,
                PATH=tmp + os.pathsep + os.environ["PATH"],
                PYTHONPATH=str(ROOT),
                REUSE=json.dumps({"face": repository("face") + "@sha256:" + digest}),
            )

            def accepted() -> bool:
                return (
                    subprocess.run(
                        ["bash", "-c", check],
                        check=False,
                        cwd=root,
                        env=env,
                        capture_output=True,
                    ).returncode
                    == 0
                )

            self.assertTrue(accepted())
            for role in ("face", "gateway"):
                pin = checked / role / "index.sha256"
                pin.write_text("0" * 64)
                self.assertFalse(accepted())
                pin.write_text(digest)
            (checked / "face/layout").mkdir()
            self.assertFalse(accepted())
            (checked / "face/layout").rmdir()
            (checked / "face").rename(root / "removed")
            self.assertFalse(accepted())
