"""Check what the local fast checks select, skip and reject."""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.ci import fast_checks as fast
from tools.ci.python_images import ROOT


def selected(*paths: str) -> tuple[dict[str, fast.Check], str]:
    with patch.object(fast, "changed_paths", return_value=list(paths)):
        checks, skipped = fast.select("0" * 40)
    return {check.name: check for check in checks}, "\n".join(skipped)


class SelectionTests(unittest.TestCase):
    def test_documentation_needs_no_code_checks(self) -> None:
        checks, skipped = selected("docs/guide.md")
        self.assertEqual(
            set(checks),
            {"source inventory", "whitespace", "tools.ci.test_agent_guidance"},
        )
        self.assertFalse(skipped)

    def test_changed_areas_select_their_checks(self) -> None:
        with patch.object(fast, "rustfmt", return_value=("cargo", "fmt")):
            rust, skipped = selected("apps/gateway/src/main.rs")
        self.assertIn("cargo fmt", rust)
        self.assertIn("config validation", rust)
        self.assertIn("Clippy", skipped)
        worker, _ = selected("workers/ocr/src/main.py")
        self.assertIn("workers/ocr lint", worker)
        self.assertNotIn("cargo fmt", worker)
        self.assertIn("Publikit copy", selected("bun.lock")[0])

    def test_missing_tools_are_named(self) -> None:
        with patch("shutil.which", return_value=None):
            checks, skipped = selected("tools/ci/test_workflows.py", "a.rs")
        self.assertIn("cargo fmt: missing the Rust toolchain", skipped)
        self.assertNotIn("tools.ci.test_workflows", checks)
        self.assertIn("tools.ci.test_workflows", skipped)

    def test_test_modules_exist(self) -> None:
        for module in fast.WINDOWS_TESTS | set(fast.TEST_PROGRAMS):
            path = ROOT / (module.replace(".", "/") + ".py")
            self.assertTrue(path.is_file(), module)

    def test_lint_steps_come_from_ci(self) -> None:
        (ruff,) = fast.ci_commands("Ruff")
        self.assertEqual(ruff[:4], (sys.executable, "-m", "ruff", "check"))
        self.assertIn("tools/ci", ruff)
        for command in (ruff, *fast.ci_commands("Mypy")):
            for word in command[4:]:
                if not word.startswith("-"):
                    self.assertTrue((ROOT / word).exists(), word)
        self.assertIn("tools/ci/scope.py", fast.ci_commands("Mypy")[1])
        self.assertIn("tools/ci/test_fast_checks.py", fast.ci_commands("Mypy")[1])


class ExecutionTests(unittest.TestCase):
    def test_lint_failure_fails_and_shows_the_reason(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "unused.py"
            source.write_text("import os\n")
            lint = (sys.executable, "-m", "ruff", "check", "--no-cache", str(source))
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                status = fast.execute([fast.Check("ruff", (lint,))], ["x: no y"])
        self.assertEqual(status, 1)
        self.assertIn("F401", output.getvalue())
        self.assertIn("SKIPPED, left to CI (no y): x", output.getvalue())

    def test_missing_program_fails(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = fast.execute([fast.Check("x", (("no-such-program",),))], [])
        self.assertEqual(status, 1)

    def test_success(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            command = (sys.executable, "-c", "print('hidden')")
            status = fast.execute([fast.Check("fine", (command,))], [])
        self.assertEqual(status, 0)
        self.assertNotIn("hidden", output.getvalue())


if __name__ == "__main__":
    unittest.main()
