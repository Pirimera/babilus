"""Run the parts of CI that need no Docker or database. prepush.py starts this in the tools environment."""

import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from tools.ci.python_images import ROOT
from tools.ci.scope import changed_paths, plan

WINDOWS = os.name == "nt"
# Other modules use POSIX features. Add a new module here once it passes on Windows.
WINDOWS_TESTS = {
    "tools.ci.test_agent_guidance",
    "tools.ci.test_blind_review",
    "tools.ci.test_dgx",
    "tools.ci.test_fast_checks",
    "tools.ci.test_image_index",
    "tools.ci.test_public_inventory",
    "tools.ci.test_sync_publikit",
    "tools.lib.test_model_install_plan",
    "tools.lib.test_release",
    "tools.lib.test_release_inventory",
    "tools.lib.test_text_clients",
}
# Programs that a module starts. Compose only renders files here.
TEST_PROGRAMS = {
    "tools.ci.test_bundle": ("docker", "jq"),
    "tools.ci.test_offline": ("docker", "jq"),
    "tools.ci.test_portable": ("docker", "jq"),
    "tools.ci.test_rollout": ("docker", "jq"),
    "tools.ci.test_scan_images": ("jq",),
    "tools.ci.test_workflows": ("jq",),
    "tools.lib.test_deployment": ("docker", "jq"),
    "tools.lib.test_gpu_qualification": ("docker", "jq"),
    "tools.lib.test_rust_compose": ("docker", "jq"),
}


@dataclass(frozen=True)
class Check:
    name: str
    commands: tuple[tuple[str, ...], ...]
    cwd: Path = ROOT


def workflow() -> Any:
    path = ROOT / ".github/workflows/ci.yml"
    return yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


def ci_commands(step: str) -> tuple[tuple[str, ...], ...]:
    """Reuse the file lists of a lint step in ci.yml, so there is no second copy."""
    steps = workflow()["jobs"]["lint-test"]["steps"]
    run = next(item["run"] for item in steps if item.get("name") == step)
    commands = []
    for line in run.replace("\\\n", " ").strip().splitlines():
        program, *words = shlex.split(line)
        tool = program.removeprefix("tools/.venv/bin/")
        if tool not in ("ruff", "mypy"):
            raise ValueError(f"Unexpected command in the {step} step")
        arguments = [part for word in words for part in expand(word)]
        # The code runs on Linux. Windows would otherwise report missing signals.
        extra = ("--platform=linux",) if tool == "mypy" else ()
        commands.append((sys.executable, "-m", tool, *extra, *arguments))
    return tuple(commands)


def expand(word: str) -> list[str]:
    """Expand the braces and globs that bash expands in CI."""
    if match := re.fullmatch(r"(.*)\{([^{}]+)\}(.*)", word):
        before, options, after = match.groups()
        return [before + option + after for option in options.split(",")]
    if "*" in word:
        return sorted(p.relative_to(ROOT).as_posix() for p in ROOT.glob(word))
    return [word]


def bash() -> str | None:
    if not WINDOWS:
        return shutil.which("bash")
    # A plain "bash" may be WSL. Use the one that belongs to Git.
    location = subprocess.check_output(["git", "--exec-path"], text=True).strip()
    return next(
        (
            str(parent / "bin/bash.exe")
            for parent in Path(location).parents
            if (parent / "bin/bash.exe").is_file()
        ),
        None,
    )


def rustfmt() -> tuple[str, ...] | None:
    """Return the formatter of CI's toolchain. Never let rustup download one."""
    text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    pin = re.search(r"rustup override set (\S+)", text)
    if not pin or not shutil.which("rustup"):
        return None
    installed = subprocess.run(
        ["rustup", "toolchain", "list"], capture_output=True, text=True, check=False
    ).stdout
    if not re.search(rf"^{re.escape(pin[1])}-", installed, re.MULTILINE):
        return None
    return ("rustup", "run", pin[1], "cargo", "fmt", "--all", "--check")


def select(base: str) -> tuple[list[Check], list[str]]:
    python = sys.executable
    paths = changed_paths(base)
    scope: Any = plan(paths, "push")
    skipped: list[str] = []
    checks = [
        Check(
            "source inventory",
            ((python, "-I", "tools/release/public_inventory.py", "--check"),),
        )
    ]
    if not scope["code"]:
        checks.append(Check("whitespace", (("git", "diff", "--check", base, "HEAD"),)))
        module = "tools.ci.test_agent_guidance"
        checks.append(Check(module, ((python, "-m", "unittest", module),)))
        return checks, skipped

    checks.append(Check("ruff", ci_commands("Ruff")))
    # Both commands write to one cache, so keep them in sequence.
    checks.append(Check("mypy", ci_commands("Mypy")))
    checks.append(
        Check("config validation", ((python, "-m", "tools.ci.validate_config"),))
    )
    if shell := bash():
        script = "tools/ci/check-config-legacy.sh"
        checks.append(Check("config layout", ((shell, script),)))
    else:
        skipped.append("config layout: bash is missing")

    if scope["gateway"]:
        ruff = (python, "-m", "ruff")
        checks.append(
            Check(
                "tests lint and format",
                ((*ruff, "check", "tests"), (*ruff, "format", "--check", "tests")),
            )
        )
        skipped.append(
            "Clippy, Rust tests and database suites: too slow or need local stores"
        )
    if paths is None or any(path.endswith(".rs") for path in paths):
        if command := rustfmt():
            checks.append(Check("cargo fmt", (command,)))
        else:
            skipped.append("cargo fmt: missing the Rust toolchain pinned in ci.yml")
    if scope["console"]:
        sync = (python, "tools/dev/sync-publikit.py", "--check")
        checks.append(Check("Publikit copy", (sync,)))
        bun = shutil.which("bun")
        if bun and (ROOT / "node_modules").is_dir():
            for task in ("typecheck", "test"):
                checks.append(Check(f"console {task}", ((bun, "run", task),)))
        else:
            skipped.append(
                "console typecheck and tests: bun or its packages are missing"
            )

    for service in (scope["tests"] or {"include": []})["include"]:
        project = service["project"]
        lint = (python, "-m", "ruff", "check", project)
        checks.append(Check(f"{project} lint", (lint,)))
        folder = "Scripts/python.exe" if WINDOWS else "bin/python"
        own = ROOT / project / ".venv" / folder
        if WINDOWS:
            skipped.append(f"{project} tests: need Linux or WSL")
        elif not own.exists():
            skipped.append(f"{project} tests: no prepared environment")
        else:
            command = (str(own), "-m", "pytest", "-q", "-p", "no:cacheprovider")
            checks.append(Check(f"{project} tests", (command,), ROOT / project))

    for file in sorted(
        [*ROOT.glob("tools/lib/test_*.py"), *ROOT.glob("tools/ci/test_*.py")]
    ):
        module = ".".join(file.relative_to(ROOT).with_suffix("").parts)
        missing = [p for p in TEST_PROGRAMS.get(module, ()) if not shutil.which(p)]
        if WINDOWS and module not in WINDOWS_TESTS:
            skipped.append(f"{module}: need Linux or WSL")
        elif missing:
            skipped.append(f"{module}: missing {' and '.join(missing)}")
        else:
            checks.append(Check(module, ((python, "-m", "unittest", module),)))
    return checks, skipped


def run(check: Check) -> tuple[bool, str, float]:
    started = time.monotonic()
    output = ""
    passed = True
    for command in check.commands:
        try:
            result = subprocess.run(
                command,
                cwd=check.cwd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
        except OSError as error:
            return False, output + str(error), time.monotonic() - started
        output += result.stdout
        passed &= result.returncode == 0
    return passed, output, time.monotonic() - started


def execute(checks: list[Check], skipped: list[str]) -> int:
    failures = []
    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
        for check, (passed, output, seconds) in zip(checks, pool.map(run, checks)):
            print(f"{'ok  ' if passed else 'FAIL'} {check.name} ({seconds:.1f}s)")
            if not passed:
                failures.append(f"--- {check.name}\n{output.strip()[-4000:]}")
    reasons: dict[str, list[str]] = {}
    for entry in skipped:
        name, reason = entry.split(": ", 1)
        reasons.setdefault(reason, []).append(name)
    for reason, names in reasons.items():
        print(f"SKIPPED, left to CI ({reason}): {', '.join(names)}")
    print("\n".join(failures), flush=True)
    return int(bool(failures))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="", help="Commit to compare with HEAD")
    # Tool output may contain characters that a Windows console cannot show.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")  # type: ignore[union-attr]
    return execute(*select(parser.parse_args().base))


if __name__ == "__main__":
    raise SystemExit(main())
