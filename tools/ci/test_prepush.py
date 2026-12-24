"""Push between disposable local repositories through the real hook. Nothing leaves the machine.

A stub scanner is used unless BABILUS_TEST_GITLEAKS names the real one. CI runs both.
"""

import io
import os
import re
import secrets
import shutil
import string
import subprocess
import sys
import tempfile
import unittest
import venv
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from tools.ci import prepush

ROOT = Path(__file__).resolve().parents[2]
REAL = os.environ.get("BABILUS_TEST_GITLEAKS")
STUB = f"""import json, os, re, subprocess, sys
if sys.argv[1] == "version":
    print("{prepush.GITLEAKS}")
    raise SystemExit
if os.environ.get("STUB_ERROR"):
    print("ERR [git] fatal: bad object")
    print("INF 0 commits scanned.")
    raise SystemExit
options = dict(a[2:].split("=", 1) for a in sys.argv if a.startswith("--") and "=" in a)
assert options["redact"] == "100"
log = subprocess.check_output(["git", "log", "-p", *options["log-opts"].split()], text=True)
found = re.findall("ghp_[0-9A-Za-z]{{36}}", log)
item = dict(RuleID="github-pat", File="notes.txt", StartLine=1, Commit="0" * 40)
with open(options["report-path"], "w") as report:
    json.dump([item] * len(found), report)
commits = subprocess.check_output(["git", "rev-list", "--count", *options["log-opts"].split("--pretty=medium ")[1].split()], text=True)
print("INF " + os.environ.get("STUB_COUNT", commits.strip()) + " commits scanned.")
raise SystemExit(int(options["exit-code"]) if found else 0)
"""
CHECKS = """import os, sys
print("fast checks ran", *sys.argv[1:])
raise SystemExit(int(os.environ.get("STUB_STATUS", "0")))
"""


def fake_token() -> str:
    # Never write a complete token in this file. CI scans the source history.
    alphabet = string.ascii_letters + string.digits
    return "ghp_" + "".join(secrets.choice(alphabet) for _ in range(36))


@unittest.skipIf(os.name == "nt" and not REAL, "Set BABILUS_TEST_GITLEAKS on Windows")
class PushTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.top = Path(temp.name).resolve() / "with space"
        self.top.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env |= {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": str(self.top / "no-config"),
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.invalid",
        }
        self.repo = self.top / "clone"
        self.git("init", "-q", "--bare", str(self.top / "remote.git"), cwd=self.top)
        self.git("init", "-q", "-b", "main", str(self.repo), cwd=self.top)
        self.git("remote", "add", "origin", str(self.top / "remote.git"))
        self.commit("README.md", "Before the hook existed")
        self.git("push", "-q", "origin", "main", "main:refs/heads/old")
        for name in (".githooks/pre-push", "tools/ci/prepush.py"):
            target = self.repo / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((ROOT / name).read_bytes().replace(b"\r\n", b"\n"))
        (self.repo / "tools/ci/fast_checks.py").write_text(CHECKS)
        (self.repo / ".gitignore").write_text(".venv/\n__pycache__/\n")
        self.git("add", ".")
        self.git("update-index", "--chmod=+x", ".githooks/pre-push")
        (self.repo / ".githooks/pre-push").chmod(0o755)
        self.git("commit", "-qm", "Add the hook")
        self.git("push", "-q", "origin", "main")
        suffix = ".exe" if os.name == "nt" else ""
        name = f"gitleaks-{prepush.GITLEAKS}{suffix}"
        self.scanner = self.repo / ".git/babilus-tools" / name
        self.scanner.parent.mkdir()
        if REAL:
            shutil.copyfile(REAL, self.scanner)
        else:
            # An interpreter path with a space does not work in a #! line.
            stub = self.top / "stub.py"
            stub.write_text(STUB)
            self.scanner.write_text(
                f'#!/bin/sh\nexec "{sys.executable}" "{stub}" "$@"\n'
            )
        self.scanner.chmod(0o755)
        enabled = self.command("--enable")
        self.assertEqual(enabled.returncode, 0, enabled.stderr)
        self.assertNotIn("Downloading", enabled.stderr)
        self.git("switch", "-qc", "feature")

    def git(self, *args: str, cwd: Path | None = None) -> str:
        result = self.attempt(*args, cwd=cwd)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def attempt(
        self, *args: str, cwd: Path | None = None, **extra: str
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=cwd or self.repo,
            env=self.env | extra,
            capture_output=True,
            text=True,
            check=False,
        )

    def command(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "tools/ci/prepush.py", *args],
            cwd=self.repo,
            env=self.env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )

    def commit(self, name: str, text: str, cwd: Path | None = None) -> str:
        ((cwd or self.repo) / name).write_text(text + "\n")
        self.git("add", name, cwd=cwd)
        self.git("commit", "-qm", f"Change {name}", cwd=cwd)
        return self.git("rev-parse", "HEAD", cwd=cwd)

    def leak(self) -> str:
        token = fake_token()
        self.commit("notes.txt", f"token = {token}")
        return token

    def remote_refs(self) -> set[str]:
        listing = self.git("ls-remote", str(self.top / "remote.git")).splitlines()
        return {line.split("\t")[1] for line in listing}

    def passes(self, *args: str, cwd: Path | None = None, **extra: str) -> str:
        result = self.attempt("push", *args, cwd=cwd, **extra)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout + result.stderr

    def blocks(self, *args: str, cwd: Path | None = None, **extra: str) -> str:
        before = self.remote_refs()
        result = self.attempt("push", *args, cwd=cwd, **extra)
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("Push blocked", result.stderr)
        self.assertEqual(self.remote_refs(), before)
        return result.stdout + result.stderr

    def prepare_checks(self) -> None:
        venv.create(self.repo / "tools/.venv", with_pip=False)

    def test_secret_blocks_without_printing_it(self) -> None:
        token = self.leak()
        output = self.blocks("origin", "feature")
        self.assertIn("github-pat: notes.txt:1", output)
        self.assertNotIn(token, output)
        self.assertNotIn(token[4:14], output)
        # Deleting the line later still publishes the earlier commit.
        self.commit("notes.txt", "clean")
        self.assertNotIn(token, self.blocks("origin", "feature"))
        manual = self.command()
        self.assertEqual(manual.returncode, 1)
        self.assertNotIn(token, manual.stdout + manual.stderr)

    def test_clean_branch_update_and_deletion(self) -> None:
        self.commit("a.txt", "a")
        self.assertIn("Secret scan of 1 outgoing", self.passes("origin", "feature"))
        self.commit("a.txt", "b")
        self.assertIn("Secret scan of 1 outgoing", self.passes("origin", "feature"))
        self.git("commit", "-q", "--amend", "-m", "Rewritten")
        self.assertIn(
            "Secret scan of 1 outgoing", self.passes("-f", "origin", "feature")
        )
        self.assertIn(
            "remote already has", self.passes("origin", "feature:refs/heads/copy")
        )
        self.scanner.unlink()
        self.assertIn(
            "only deletes", self.passes("origin", ":feature", PATH=self.bare_path())
        )
        self.assertNotIn("refs/heads/feature", self.remote_refs())

    def bare_path(self) -> str:
        """Drop directories that contain an installed gitleaks."""
        folders = self.env["PATH"].split(os.pathsep)
        return os.pathsep.join(
            f for f in folders if not shutil.which("gitleaks", path=f)
        )

    def test_tags_and_several_refs(self) -> None:
        self.git("tag", "-am", "Published commit", "v1", "main")
        self.assertIn("remote already has", self.passes("origin", "v1"))
        self.commit("a.txt", "a")
        self.git("branch", "clean")
        self.git("switch", "-qc", "other")
        self.leak()
        self.git("tag", "-am", "Private commit", "v2")
        self.blocks("origin", "v2")
        self.blocks("origin", "clean", "other")
        self.blocks("origin", "clean", "other", ":old")
        self.git("switch", "-q", "main")
        output = self.passes("origin", "clean", ":old")
        self.assertIn("not checked out here", output)
        self.assertIn("refs/heads/clean", self.remote_refs())

    def test_only_outgoing_commits_are_scanned(self) -> None:
        self.leak()
        self.git("push", "-q", "--no-verify", "origin", "feature")
        self.commit("a.txt", "a")
        self.assertIn("Secret scan of 1 outgoing", self.passes("origin", "feature"))
        # Tracking refs of the previous URL say nothing about another destination.
        second = str(self.top / "second.git")
        self.git("init", "-q", "--bare", second, cwd=self.top)
        self.blocks(second, "feature")
        self.git("remote", "set-url", "--push", "origin", second)
        self.blocks("origin", "feature")
        self.git("remote", "set-url", "origin", second)
        self.blocks("origin", "feature")

    def test_commit_that_left_the_remote_is_scanned_again(self) -> None:
        self.leak()
        self.git("push", "-q", "--no-verify", "origin", "feature")
        remote = self.top / "remote.git"
        self.git("update-ref", "-d", "refs/heads/feature", cwd=remote)
        self.assertTrue(self.git("rev-parse", "origin/feature"))
        self.blocks("origin", "feature")

    def test_missing_scanner_blocks_with_instructions(self) -> None:
        self.commit("a.txt", "a")
        self.scanner.unlink()
        output = self.blocks("origin", "feature", PATH=self.bare_path())
        self.assertIn("prepush.py --enable", output)
        self.assertIn(prepush.GITLEAKS, output)

    @unittest.skipIf(REAL, "Needs a scanner with a simulated Git failure")
    def test_incomplete_scan_blocks_despite_exit_zero(self) -> None:
        self.commit("a.txt", "a")
        self.assertIn(
            "did not complete", self.blocks("origin", "feature", STUB_ERROR="1")
        )

    @unittest.skipUnless(REAL, "Needs the real scanner")
    def test_real_scanner_reports_a_git_failure(self) -> None:
        # An unknown revision makes git log fail while gitleaks exits with 0.
        error = io.StringIO()
        with (
            patch.object(prepush, "ROOT", self.repo),
            redirect_stderr(error),
            self.assertRaisesRegex(prepush.Blocked, "did not complete"),
        ):
            prepush.scan(["1" * 40], ["1" * 40])

    def test_personal_git_settings_do_not_hide_a_secret(self) -> None:
        token = self.leak()
        for setting in (
            "color.ui=always",
            "format.pretty=oneline",
            "log.date=relative",
            "log.showRoot=false",
            "diff.noprefix=true",
        ):
            with self.subTest(setting=setting):
                name, value = setting.split("=")
                self.git("config", name, value)
                self.assertNotIn(token, self.blocks("origin", "feature"))
                self.git("config", "--unset", name)

    @unittest.skipIf(REAL, "Needs a scanner that reads no commit")
    def test_scan_that_misses_commits_blocks(self) -> None:
        self.commit("a.txt", "a")
        self.assertIn(
            "did not complete", self.blocks("origin", "feature", STUB_COUNT="0")
        )

    def test_replace_refs_do_not_hide_a_commit(self) -> None:
        self.leak()
        self.git("replace", "main", "feature")
        self.blocks("origin", "feature")

    def test_root_commit_is_scanned(self) -> None:
        self.git("config", "log.showRoot", "false")
        self.git("switch", "-q", "--orphan", "root")
        self.leak()
        self.git("switch", "-q", "feature")
        self.blocks("origin", "root")

    def test_fast_checks_block_or_are_reported_as_skipped(self) -> None:
        self.commit("a.txt", "a")
        self.prepare_checks()
        output = self.blocks("origin", "feature", STUB_STATUS="1")
        self.assertIn("a fast check failed", output)
        output = self.passes("origin", "feature")
        self.assertIn(f"fast checks ran --base {self.git('rev-parse', 'main')}", output)
        shutil.rmtree(self.repo / "tools/.venv")
        self.commit("a.txt", "b")
        self.assertIn("SKIPPED all fast checks", self.passes("origin", "feature"))

    def test_worktrees_share_the_setting(self) -> None:
        current, old = self.top / "current tree", self.top / "old tree"
        self.git("worktree", "add", "-q", "-b", "current", str(current))
        self.git("worktree", "add", "-q", "-b", "older", str(old), "origin/old")
        token = fake_token()
        self.commit("notes.txt", f"token = {token}", cwd=current)
        self.assertNotIn(token, self.blocks("origin", "current", cwd=current))
        self.git("reset", "-q", "--hard", "HEAD~1", cwd=current)
        (current / "folder").mkdir()
        self.commit("folder/a.txt", "a", cwd=current)
        output = self.passes("origin", "current", cwd=current / "folder")
        self.assertIn("Secret scan of 1 outgoing", output)
        # A branch without the hook files pushes as before, without any checks.
        self.commit("a.txt", "a", cwd=old)
        output = self.passes("origin", "older", cwd=old)
        self.assertNotIn("Secret scan", output)

    def test_enable_keeps_other_hooks(self) -> None:
        self.assertEqual(self.command("--enable").returncode, 0)
        self.git("config", "core.hooksPath", "elsewhere")
        self.assertIn("already elsewhere", self.command("--enable").stderr)
        self.git("config", "--unset", "core.hooksPath")
        hooks = self.repo / ".git/hooks"
        hooks.mkdir(exist_ok=True)
        (hooks / "pre-commit").write_text("#!/bin/sh\n")
        self.assertIn("pre-commit", self.command("--enable").stderr)


class PinTests(unittest.TestCase):
    def test_scanner_pin_matches_ci(self) -> None:
        text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        archive = f"gitleaks_{prepush.GITLEAKS}_linux_x64.tar.gz"
        self.assertEqual(set(re.findall(r"gitleaks_[\w.]+?\.tar\.gz", text)), {archive})
        self.assertIn(f"/v{prepush.GITLEAKS}/{archive}", text)
        self.assertIn(f"{prepush.ARCHIVES['linux_x64.tar.gz']}  scan.tar.gz", text)
        self.assertNotIn(".gitleaks.toml", {path.name for path in ROOT.iterdir()})

    def test_download_with_another_checksum_is_rejected(self) -> None:
        with (
            patch("urllib.request.urlopen") as urlopen,
            patch("platform.machine", return_value="x86_64"),
            redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(prepush.Blocked, "checksum"),
        ):
            urlopen.return_value.__enter__.return_value.read.return_value = b"other"
            prepush.install_scanner()

    def test_hook_is_executable_with_unix_line_endings(self) -> None:
        entry = subprocess.check_output(
            ["git", "ls-files", "--stage", "--eol", ".githooks/pre-push"],
            cwd=ROOT,
            text=True,
        )
        self.assertTrue(entry.startswith("100755 "), entry)
        self.assertIn("i/lf", entry)
        self.assertIn("eol=lf", entry)


if __name__ == "__main__":
    unittest.main()
