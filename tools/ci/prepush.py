"""Scan outgoing commits for secrets, then run the fast checks. Standard library only."""

import argparse
import hashlib
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOOKS = ".githooks"
# test_prepush.py compares this pin with the scanner in ci.yml.
GITLEAKS = "8.30.1"
ARCHIVES = {
    "linux_x64.tar.gz": "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb",
    "linux_arm64.tar.gz": "e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080",
    "darwin_x64.tar.gz": "dfe101a4db2255fc85120ac7f3d25e4342c3c20cf749f2c20a18081af1952709",
    "darwin_arm64.tar.gz": "b40ab0ae55c505963e365f271a8d3846efbc170aa17f2607f13df610a9aeb6a5",
    "windows_x64.zip": "d29144deff3a68aa93ced33dddf84b7fdc26070add4aa0f4513094c8332afc4e",
    "windows_arm64.zip": "b95f5e4f5c425cedca7ee203d9afd29597e692c4924a12ed42f970537c72cc0f",
}
LEAKS = 3
# Personal settings such as color.ui=always make gitleaks read no commit and still exit 0.
LOG_OPTIONS = (
    "--no-ext-diff",
    "--no-textconv",
    "--no-color",
    "--no-decorate",
    "--no-show-signature",
    "--date=default",
    "--src-prefix=a/",
    "--dst-prefix=b/",
)


class Blocked(Exception):
    """The push must not continue."""


def say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def git(*args: str, data: str = "") -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=ROOT,
        input=data,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode:
        raise Blocked(f"git {args[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def git_ok(*args: str) -> bool:
    return not subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, check=False
    ).returncode


def isolate() -> None:
    """Git exports the repository of the push. The checks also use other repositories."""
    for name in git("rev-parse", "--local-env-vars").split():
        os.environ.pop(name, None)
    # CI scans with the default rules, so a personal configuration must not apply.
    for name in [key for key in os.environ if key.startswith("GITLEAKS_")]:
        del os.environ[name]
    # A root commit is a normal commit for the scan. Git has no option for this.
    # Replace refs change history only in this clone. A push sends the original.
    os.environ |= {
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "log.showRoot",
        "GIT_CONFIG_VALUE_0": "true",
    }


def private_copy() -> Path:
    # The common directory is shared by all worktrees and never committed.
    common = Path(ROOT, git("rev-parse", "--git-common-dir"))
    suffix = ".exe" if os.name == "nt" else ""
    return common / "babilus-tools" / f"gitleaks-{GITLEAKS}{suffix}"


def find_scanner() -> str | None:
    for candidate in (str(private_copy()), shutil.which("gitleaks")):
        if candidate and Path(candidate).is_file():
            try:
                result = subprocess.run(
                    [candidate, "version"], capture_output=True, text=True, check=False
                )
            except OSError:
                continue
            if result.returncode == 0 and result.stdout.strip() == GITLEAKS:
                return candidate
    return None


def install_scanner() -> None:
    machine = platform.machine().lower()
    arch = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(machine, machine)
    kind = "zip" if os.name == "nt" else "tar.gz"
    name = f"{platform.system().lower()}_{arch}.{kind}"
    if name not in ARCHIVES:
        raise Blocked(f"No pinned gitleaks {GITLEAKS} build for {name}.")
    url = (
        "https://github.com/gitleaks/gitleaks/releases/download/"
        f"v{GITLEAKS}/gitleaks_{GITLEAKS}_{name}"
    )
    say(f"Downloading {url}")
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read()
    except OSError as error:
        raise Blocked(f"The gitleaks download failed: {error}") from error
    if hashlib.sha256(data).hexdigest() != ARCHIVES[name]:
        raise Blocked("The gitleaks download does not match its pinned checksum.")
    if kind == "zip":
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            binary = bundle.read("gitleaks.exe")
    else:
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            member = archive.extractfile("gitleaks")
            assert member
            binary = member.read()
    target = private_copy()
    target.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        staged = Path(temp) / target.name
        staged.write_bytes(binary)
        staged.chmod(0o755)
        staged.replace(target)
    if not find_scanner():
        raise Blocked(f"{target} does not run on this machine.")
    say(f"Installed {target}")


def enable() -> None:
    """Change only this clone. Its worktrees share the setting."""
    configured = subprocess.run(
        ["git", "config", "--get", "core.hooksPath"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    if configured not in ("", HOOKS):
        raise Blocked(f"core.hooksPath is already {configured}. Combine them yourself.")
    if not configured:
        folder = Path(ROOT, git("rev-parse", "--git-path", "hooks"))
        active = [p.name for p in folder.glob("*") if p.suffix != ".sample"]
        if active:
            raise Blocked(f"{HOOKS} would replace existing hooks: {', '.join(active)}")
    if not find_scanner():
        install_scanner()
    # A relative path resolves in each worktree. One without the folder has no hook.
    git("config", "--local", "core.hooksPath", HOOKS)
    say(f"Enabled {HOOKS} for this clone and all of its worktrees.")
    say("Undo with: git config --local --unset core.hooksPath")


def outgoing(tips: list[str], destination: str) -> list[str]:
    """List commits that the destination does not have yet, then boundaries with a dash.

    Ask the destination. Local tracking refs can be stale or belong to a previous URL.
    """
    published = []
    try:
        refs = git("ls-remote", destination).splitlines()
    except Blocked:
        say("Cannot list the remote. The scan covers the whole history instead.")
    else:
        oids = sorted({line.split("\t")[0] for line in refs})
        # The remote can have objects that this clone never fetched.
        objects = git(
            "cat-file",
            "--batch-check",
            data="".join(f"{oid}^{{commit}}\n" for oid in oids),
        )
        rows = [line.split() for line in objects.splitlines()]
        published = [row[0] for row in rows if row[1] == "commit"]
    lines = [*tips, *(f"^{oid}" for oid in published)]
    return git("rev-list", "--boundary", "--stdin", data="\n".join(lines)).split()


def text_commits(revisions: list[str]) -> int:
    """Count the commits with added text. gitleaks reports at least this many."""
    log = git(
        "log",
        "--no-merges",
        *LOG_OPTIONS,
        "--format=tformat:@",
        "--numstat",
        *revisions,
    )
    return sum(
        bool(re.search(r"^[1-9]\d*\t", commit, re.MULTILINE))
        for commit in re.split(r"^@$", log, flags=re.MULTILINE)
    )


def scan(tips: list[str], listing: list[str]) -> None:
    # The published boundaries describe the range in few arguments.
    count = sum(not oid.startswith("-") for oid in listing)
    published = [oid[1:] for oid in listing if oid.startswith("-")]
    revisions = [*tips, "--not", *published] if published else tips
    scanner = find_scanner()
    if not scanner:
        raise Blocked(
            f"gitleaks {GITLEAKS} is missing or cannot run, so nothing was scanned.\n"
            f"Install it for this clone with: {Path(sys.executable).stem} tools/ci/prepush.py --enable\n"
            f"Or put version {GITLEAKS} on PATH: "
            f"https://github.com/gitleaks/gitleaks/releases/tag/v{GITLEAKS}"
        )
    say(f"Secret scan of {count} outgoing commit(s)")
    options = [*LOG_OPTIONS, "--pretty=medium", *revisions]
    with tempfile.TemporaryDirectory() as temp:
        report = Path(temp) / "report.json"
        result = subprocess.run(
            [
                scanner,
                "git",
                "--redact=100",
                "--no-banner",
                "--no-color",
                f"--exit-code={LEAKS}",
                "--report-format=json",
                f"--report-path={report}",
                "--log-opts=" + " ".join(options),
                ".",
            ],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if result.returncode == LEAKS:
            # Name the place only. The report also has the author and redacted context.
            for item in json.loads(report.read_text(encoding="utf-8")):
                say(
                    f"  {item['RuleID']}: {item['File']}:{item['StartLine']}"
                    f" in commit {item['Commit'][:12]}"
                )
            raise Blocked(
                "possible secrets found (values hidden). Remove them from every "
                "outgoing commit. A later commit that deletes the line is not enough."
            )
    # gitleaks 8.30 exits with 0 when git log fails or its output is unreadable.
    scanned = re.search(r"(\d+) commits scanned", result.stdout)
    if (
        result.returncode
        or re.search(r"\b(ERR|FTL)\b", result.stdout)
        or not scanned
        or int(scanned[1]) < text_commits(revisions)
    ):
        raise Blocked("the secret scan did not complete.\n" + result.stdout.strip())


def fast_checks(remote: str) -> None:
    folder = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    python = ROOT / "tools/.venv" / folder
    if not python.exists():
        say(
            "SKIPPED all fast checks: this worktree has no tools environment. CI will run them.\n"
            f"Prepare it with: {Path(sys.executable).stem} tools/dev/sync-python.py tools --dev"
        )
        return
    if git("status", "--porcelain"):
        say("Note: the fast checks also see your uncommitted changes.")
    base = ""
    for name in (remote, "origin"):
        ref = f"refs/remotes/{name}/main"
        if git_ok("merge-base", "HEAD", ref):
            base = git("merge-base", "HEAD", ref)
            break
    command = [str(python), "-m", "tools.ci.fast_checks", "--base", base]
    environment = {**os.environ, "PYTHONUTF8": "1"}
    if subprocess.run(
        command, cwd=ROOT, env=environment, stdin=subprocess.DEVNULL, check=False
    ).returncode:
        raise Blocked("a fast check failed.")


def check_push(lines: list[str], remote: str, url: str) -> None:
    updates = [line.split() for line in lines if line.strip()]
    # An all-zero local ID deletes the remote ref and sends no commits.
    tips = [local for _, local, _, _ in updates if set(local) != {"0"}]
    if not tips:
        say("Nothing to scan: the push only deletes refs.")
        return
    commits = [git("rev-parse", "--verify", tip + "^{commit}") for tip in tips]
    listing = outgoing(commits, url)
    new = {oid for oid in listing if not oid.startswith("-")}
    if not new:
        say("Nothing to scan: the remote already has these commits.")
        return
    scan(commits, listing)
    head = git("rev-parse", "HEAD")
    if head in commits and head in new:
        fast_checks(remote)
    if any(commit in new and commit != head for commit in commits):
        say(
            "SKIPPED fast checks for refs that are not checked out here. CI will run them."
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--enable", action="store_true", help="Install the scanner and hook here"
    )
    mode.add_argument("--hook", nargs=2, metavar=("REMOTE", "URL"))
    args = parser.parse_args()
    started = time.monotonic()
    action = "Push blocked" if args.hook else "Failed"
    try:
        isolate()
        if args.enable:
            enable()
            return 0
        if args.hook:
            check_push(sys.stdin.read().splitlines(), *args.hook)
        else:
            head = git("rev-parse", "HEAD")
            listing = outgoing([head], "origin")
            if listing:
                scan([head], listing)
            else:
                say("Nothing to scan: origin already has HEAD.")
            fast_checks("origin")
    except Blocked as error:
        say(f"{action}: {error}")
        return 1
    say(
        f"Local checks finished in {time.monotonic() - started:.0f}s. CI still decides."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
