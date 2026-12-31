"""Exercise CI event boundaries and selection without a runner or live registry."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

import yaml

from tests import shards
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
            "brand/6-dijital/babilus-renkler.css",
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
            for key, job in checks["jobs"].items():
                if (name, key) == ("ci", "scope"):
                    self.assertEqual(
                        job["permissions"],
                        dict.fromkeys(("contents", "actions", "pull-requests"), "read"),
                    )
                else:
                    self.assertNotIn("permissions", job)
                self.assertNotIn("self-hosted", job.get("runs-on", []))
        release = workflow("release")
        self.assertEqual(release["on"]["push"], {"tags": ["v*.*.*"]})
        self.assertEqual(release["jobs"]["checks"]["with"]["release"], "true")
        # A called workflow cannot request more than its caller grants.
        self.assertEqual(
            release["jobs"]["checks"]["permissions"],
            ci["jobs"]["scope"]["permissions"],
        )
        publish = release["jobs"]["publish-images"]
        self.assertEqual(set(publish["needs"]), {"source", "checks", "rescan"})
        self.assertIn("needs.checks.result == 'success'", publish["if"])
        self.assertIn("needs.rescan.result == 'success'", publish["if"])
        self.assertIn("--preserve-digests", str(publish))
        self.assertNotIn("buildx build", str(publish))
        self.assertEqual(release["jobs"]["rescan"]["permissions"]["packages"], "read")
        self.assertIn("scan-images.sh batch", str(release["jobs"]["rescan"]))
        self.assertEqual(release["jobs"]["native-startup"]["needs"], "release-manifest")


class ControlPlaneTests(unittest.TestCase):
    parts = ("control-lint", "control-build", "control-suites")

    def test_every_suite_belongs_to_one_part(self) -> None:
        listed = [name for part in shards.PARTS for name in shards.select(part)]
        self.assertCountEqual(listed, shards.suites())
        self.assertEqual(shards.select("all"), shards.suites())
        self.assertLessEqual(set(shards.SECONDS), set(shards.suites()))
        matrix = workflow("ci")["jobs"]["control-suites"]["strategy"]["matrix"]
        self.assertEqual(tuple(matrix["part"]), shards.PARTS)
        # Only the rust part prepares crates for offline test builds.
        compiled = {
            ".".join(p.relative_to(ROOT).with_suffix("").parts)
            for p in ROOT.glob("tests/*/check_*.py")
            if '"cargo"' in p.read_text()
        }
        self.assertEqual(compiled, set(shards.RUST))

    def test_missing_or_repeated_suite_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp)
            for part in shards.PARTS:
                names = shards.select(part)
                (results / f"completed-{part}").write_text("\n".join(names) + "\n")
                (results / f"contract-{part}").write_text("op 200 -\n")
            with patch.object(subprocess, "run") as run:
                shards.verify(results)
                run.assert_called_once()
                combined = (results / "coverage").read_text().splitlines()
                self.assertEqual(len(combined), len(shards.PARTS))
                file = results / "completed-3"
                whole = file.read_text()
                for text in ("", whole + shards.DATABASE + "\n", whole + "unknown\n"):
                    file.write_text(text)
                    with self.assertRaises(SystemExit):
                        shards.verify(results)
                file.unlink()
                with self.assertRaises(SystemExit):
                    shards.verify(results)
                run.assert_called_once()

    def test_failed_part_fails_the_required_check(self) -> None:
        jobs = workflow("ci")["jobs"]
        gate = jobs["control-plane"]
        self.assertNotIn("name", gate)
        self.assertEqual(gate["needs"], ["scope", *self.parts])
        self.assertEqual(
            gate["if"],
            "always() && (needs.scope.result != 'success' || "
            "needs.scope.outputs.control == 'true')",
        )
        for part in self.parts:
            self.assertEqual(jobs[part]["if"], "needs.scope.outputs.control == 'true'")
            self.assertNotIn("continue-on-error", str(jobs[part]))
        for name in (*self.parts, "control-plane"):
            # A cache could carry data from an earlier run into reused evidence.
            self.assertNotIn("actions/cache", str(jobs[name]))
        script = gate["steps"][0]["run"]
        for bad in (None, "failure", "cancelled", "skipped"):
            for position in range(4):
                results = ["success"] * 4
                if bad:
                    results[position] = bad
                done = subprocess.run(
                    ["bash", "-c", script],
                    check=False,
                    env={**os.environ, "RESULTS": " ".join(results)},
                    capture_output=True,
                )
                self.assertEqual(done.returncode == 0, bad is None)

    def test_only_a_main_push_or_release_reuses_a_result(self) -> None:
        ci = workflow("ci")
        scope = ci["jobs"]["scope"]
        step = next(s for s in scope["steps"] if s.get("id") == "evidence")
        self.assertEqual(
            step["if"],
            "github.event_name == 'push' && !inputs.release && "
            "steps.plan.outputs.gateway == 'true'",
        )
        self.assertNotIn("pull_request_target", ci["on"])
        self.assertIn("!inputs.control_tested", scope["outputs"]["control"])
        tokens = [s for s in scope["steps"] if "GH_TOKEN" in s.get("env", {})]
        self.assertEqual(tokens, [step])


class PublishTests(unittest.TestCase):
    def test_scanned_layouts_are_divided_without_loss(self) -> None:
        steps = workflow("ci")["jobs"]["scan-images"]["steps"]
        divide = next(s["run"] for s in steps if "Divide" in s.get("name", ""))
        uploads = [s["with"]["path"] for s in steps if "parts/" in str(s.get("with"))]
        for roles in (["gateway"], sorted(ROLES)):
            with tempfile.TemporaryDirectory() as tmp:
                for size, role in enumerate(roles):
                    folder = Path(tmp) / "checked" / role
                    folder.mkdir(parents=True)
                    (folder / "blob").write_bytes(b"0" * 5000 * size)
                subprocess.run(
                    ["bash", "-c", divide],
                    check=True,
                    env={**os.environ, "RUNNER_TEMP": tmp},
                )
                folders = list(Path(tmp).glob("parts/*"))
                self.assertEqual(
                    sorted(p.name for f in folders for p in f.iterdir()), roles
                )
                self.assertEqual(
                    {f"${{{{ runner.temp }}}}/parts/{f.name}/" for f in folders},
                    set(uploads),
                )
                # The first upload requires files, so it must never be empty.
                self.assertTrue(any((Path(tmp) / "parts/1").iterdir()))

    def test_parallel_publishing_stops_on_any_failed_role(self) -> None:
        steps = workflow("release")["jobs"]["publish-images"]["steps"]
        script = next(s["run"] for s in steps if "Publish without" in s.get("name", ""))
        self.assertRegex(script, re.compile(r"xargs -0 -n 1 -P 4"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skopeo = root / "skopeo"
            # The fake registry reports another digest for the role named in BROKEN.
            skopeo.write_text(
                "#!/bin/bash\nset -eu\n"
                'while [[ "$1" != --digestfile ]]; do shift; done\n'
                'file="$2"; echo "$3 $4" >> "$LOG"\n'
                'pin="$(cat "checked/$(basename "$file" .digest)/index.sha256")"\n'
                'if [[ "$file" == "digests/$BROKEN.digest" ]]; then pin=other; fi\n'
                'echo "sha256:$pin" > "$file"\n'
            )
            skopeo.chmod(0o700)
            for role in ROLES:
                folder = root / "checked" / role
                folder.mkdir(parents=True)
                if role != "face":
                    (folder / "layout").mkdir()
                (folder / "index.sha256").write_text("a" * 64)
            for broken in ("", "gateway", "vlm"):
                log = root / f"log-{broken}"
                done = subprocess.run(
                    ["bash", "-c", script],
                    check=False,
                    cwd=root,
                    env={
                        **os.environ,
                        "PATH": tmp + os.pathsep + os.environ["PATH"],
                        "IMAGE_PREFIX": "registry/babilus",
                        "GITHUB_SHA": "b" * 40,
                        "BROKEN": broken,
                        "LOG": str(log),
                    },
                    capture_output=True,
                )
                self.assertEqual(done.returncode == 0, not broken, done.stderr)
                if not broken:
                    calls = log.read_text().splitlines()
                    self.assertEqual(len(calls), 2 * len(ROLES))
                    reused = "docker://registry/babilus-face@sha256:" + "a" * 64
                    self.assertEqual(sum(c.startswith(reused) for c in calls), 2)
                    self.assertIn("babilus-rust-gateway:" + "b" * 40, str(calls))
                shutil.rmtree(root / "digests")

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
