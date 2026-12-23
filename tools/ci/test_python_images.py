"""Verify both image matrices and the local BuildKit invocation without Docker."""

import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import yaml

from tools.ci.python_images import ROOT, main, matrices
from tools.lib.release import ROLES


class PythonImageTests(unittest.TestCase):
    def test_disposable_stores_build_release_recipes_with_own_tags(self) -> None:
        stores = ROOT / "tools/ci/stores"
        compose = yaml.safe_load((stores / "compose.yml").read_text(encoding="utf-8"))
        # Later Valkey lines write snapshots that a rollback to Redis cannot open.
        for name, base in (
            ("valkey", "valkey/valkey:8.1-alpine"),
            ("postgres", "postgres:19-alpine"),
        ):
            service = compose["services"][name]
            self.assertEqual(service["image"], f"babilus-ci-{name}:test")
            context = (stores / service["build"]["context"]).resolve()
            self.assertEqual(context, ROOT / "deploy/images" / name)
            self.assertRegex(
                (context / "Dockerfile").read_text(encoding="utf-8"),
                rf"(?m)^FROM {base}@sha256:[a-f0-9]{{64}}$",
            )

    def test_github_outputs_match_compose_and_every_project(self) -> None:
        with patch("subprocess.run") as run, redirect_stdout(io.StringIO()) as output:
            main(["--github"])
        run.assert_not_called()
        lines = dict(line.split("=", 1) for line in output.getvalue().splitlines())
        tests = json.loads(lines["tests"])["include"]
        builds = json.loads(lines["builds"])["include"]
        projects = {
            p.parent.name: str(p.parent.relative_to(ROOT))
            for p in ROOT.glob("workers/*/pyproject.toml")
        }
        projects["training"] = "apps/training"
        self.assertCountEqual(
            [(item["name"], item["project"]) for item in tests], projects.items()
        )
        self.assertCountEqual([b["name"] for b in builds], ROLES)

        deploy = ROOT / "deploy/compose"
        services = {}
        for layer in ("base", "inference", "generation", "training"):
            path = deploy / f"{layer}.yaml"
            services.update(
                yaml.safe_load(path.read_text(encoding="utf-8"))["services"]
            )
        self.assertCountEqual(
            [role for role in projects if role != "training"],
            [
                args["WORKER"]
                for entry in services.values()
                if "WORKER" in (args := entry.get("build", {}).get("args", {}))
            ],
        )
        for build in builds:
            role = build["name"]
            service = {
                "training": "fine-tune-runner",
                "gateway": "gateway",
                "job-consumer": "job-consumer",
                "ops-console": "ops-console",
                "console": "console",
                "postgres": "postgres",
                "valkey": "valkey",
            }.get(role, f"{role}-service")
            with self.subTest(role=role):
                expected = services[service]["build"]
                self.assertEqual(
                    (deploy / expected["context"]).resolve(), ROOT / build["context"]
                )
                self.assertEqual(
                    build["dockerfile"], expected.get("dockerfile", "Dockerfile")
                )
                self.assertEqual(build.get("target"), expected.get("target"))
                args = dict(s.split("=", 1) for s in build["build_args"].splitlines())
                expected_args = expected.get("args", {}).copy()
                if "WORKER" in expected_args:
                    expected_args.setdefault("APT_PACKAGES", "")
                self.assertEqual(args, expected_args)
                if role in projects:
                    row = next(test for test in tests if test["name"] == role)
                    self.assertEqual(row["packages"], args.get("APT_PACKAGES", ""))

    def test_missing_or_extra_worker_fails(self) -> None:
        workers = ROOT / "workers"
        metadata = yaml.safe_load((workers / "worker-images.yaml").read_text())
        for invalid in ({}, {**metadata, "extra": {}}):
            with (
                patch("yaml.safe_load", return_value=invalid),
                self.assertRaises(ValueError),
            ):
                matrices(workers)

    def test_requests_clean_test_stages_in_order(self) -> None:
        with patch("subprocess.run") as run:
            main(["ocr", "training"])
        base = [
            "docker",
            "buildx",
            "build",
            "--progress=plain",
            "--no-cache",
            "--output=type=cacheonly",
            "--target",
            "test",
            "-f",
        ]
        worker, training = run.call_args_list
        ocr = next(b for b in matrices(ROOT / "workers")[1] if b["name"] == "ocr")
        args = [
            item
            for arg in ocr["build_args"].splitlines()
            for item in ("--build-arg", arg)
        ]
        self.assertEqual(worker.args[0], [*base, "workers/Dockerfile", *args, "."])
        self.assertEqual(training.args[0], [*base, "apps/training/Dockerfile", "."])
        for call in run.call_args_list:
            self.assertEqual(call.kwargs, {"cwd": ROOT, "check": True})

    def test_default_runs_all_workers_and_training(self) -> None:
        with patch("subprocess.run") as run:
            main([])
        self.assertEqual(run.call_count, len(matrices(ROOT / "workers")[0]))

    def test_unknown_role_prevents_partial_builds(self) -> None:
        with (
            patch("subprocess.run") as run,
            redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit),
        ):
            main(["llm", "unknown"])
        run.assert_not_called()

    def test_image_runner_rejects_skipped_modules_and_tests(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            runner = Path("tools/ci/run_image_tests.py")
            (root / runner.parent).mkdir(parents=True)
            shutil.copyfile(ROOT / runner, root / runner)
            tests = root / "apps/training/tests"
            tests.mkdir(parents=True)
            (tests / "test_engine.py").write_text(
                "import pytest\n"
                "def test_available(): pass\n"
                "def test_engine(): pytest.skip('unavailable')\n"
            )
            (tests / "test_module.py").write_text(
                "import pytest\npytest.skip('missing module', allow_module_level=True)\n"
            )
            result = subprocess.run(
                [sys.executable, "-I", str(runner), "training"],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Skipped image tests:", result.stderr)
            self.assertIn("test_module.py", result.stderr)
            self.assertIn("test_engine.py::test_engine", result.stderr)
