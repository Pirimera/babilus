"""Exercise the locked installer without touching a real virtual environment."""

import os
import runpy
import subprocess
import sys
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
COMMAND = str(ROOT / "tools" / "dev" / "sync-python.py")
PIN = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["uv"][
    "required-version"
]


class PythonSyncTests(unittest.TestCase):
    def test_each_project_gets_an_isolated_locked_environment(self) -> None:
        for project in ("tools", "workers/llm", "apps/training"):
            with (
                self.subTest(project=project),
                patch.dict(os.environ, UV_PROJECT_ENVIRONMENT="/unrelated"),
                patch.object(sys, "argv", [COMMAND, project, "--dev"]),
                patch("shutil.which", return_value="/local/uv"),
                patch("subprocess.run") as run,
            ):
                run.return_value.stdout = f"uv {PIN.removeprefix('==')} (local)"
                runpy.run_path(COMMAND, run_name="__main__")
                invocation = run.call_args
                args = invocation.args[0]
                self.assertEqual(args[:3], ["/local/uv", "sync", "--locked"])
                self.assertEqual(args[args.index("--python") + 1], "3.11")
                self.assertEqual(args[args.index("--project") + 1], project)
                self.assertEqual(
                    invocation.kwargs["env"]["UV_PROJECT_ENVIRONMENT"],
                    str(ROOT / project / ".venv"),
                )
                self.assertEqual("worker-tests" in args, project.startswith("workers/"))
                self.assertIn("--no-install-project", args)
                self.assertIn("--extra", args)
                self.assertIn("--no-editable", args)
                self.assertTrue(invocation.kwargs["check"])

    def test_wheel_check_uses_a_disposable_isolated_runtime(self) -> None:
        for project in ("workers/vlm", "apps/training"):
            with (
                self.subTest(project=project),
                patch.object(sys, "argv", [COMMAND, project, "--check-wheel"]),
                patch("shutil.which", return_value="/local/uv"),
                patch("subprocess.run") as run,
            ):
                run.return_value.stdout = f"uv {PIN.removeprefix('==')}"
                runpy.run_path(COMMAND, run_name="__main__")
                _, install, package, service = run.call_args_list
                args = install.args[0]
                for option in ("--locked", "--no-dev", "--no-editable"):
                    self.assertIn(option, args)
                self.assertNotIn("--no-install-project", args)
                target = Path(install.kwargs["env"]["UV_PROJECT_ENVIRONMENT"])
                self.assertFalse(target.exists())
                for probe in (package, service):
                    self.assertEqual(
                        probe.args[0][:2], [str(target / "bin/python"), "-I"]
                    )
                    self.assertEqual(Path(probe.kwargs["cwd"]), target.parent)
                    self.assertTrue(probe.kwargs["check"])

    def test_other_resolver_is_replaced_only_for_the_current_invocation(self) -> None:
        with (
            patch.object(
                sys, "argv", [COMMAND, "apps/training", "--environment", "/opt/venv"]
            ),
            patch("shutil.which", return_value="/other/uv"),
            patch("subprocess.run") as run,
        ):
            run.return_value.stdout = "uv 0.0.1"
            runpy.run_path(COMMAND, run_name="__main__")
            _, install, sync = run.call_args_list
            self.assertIn("uv" + PIN, install.args[0])
            self.assertIn("--target", install.args[0])
            self.assertNotEqual(sync.args[0][0], "/other/uv")
            self.assertIn("--no-dev", sync.args[0])
            self.assertNotIn("--extra", sync.args[0])
            self.assertEqual(sync.kwargs["env"]["UV_PROJECT_ENVIRONMENT"], "/opt/venv")

    def test_stale_lock_aborts_without_an_unlocked_retry(self) -> None:
        with (
            patch.object(sys, "argv", [COMMAND, "tools"]),
            patch("shutil.which", return_value="/local/uv"),
            patch("subprocess.run") as run,
        ):
            run.side_effect = [
                subprocess.CompletedProcess(
                    ["uv"], 0, stdout=f"uv {PIN.removeprefix('==')}"
                ),
                subprocess.CalledProcessError(1, "uv sync"),
            ]
            with self.assertRaises(subprocess.CalledProcessError):
                runpy.run_path(COMMAND, run_name="__main__")
            self.assertEqual(run.call_count, 2)
