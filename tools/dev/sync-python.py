"""Install one service's locked Python 3.11 environment for local use, CI or Docker."""

import argparse
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]


def check_wheel(command: list[str], project: str) -> None:
    """Import the packaged service with only runtime dependencies outside the checkout."""
    with (ROOT / project / "pyproject.toml").open("rb") as manifest:
        name = tomllib.load(manifest)["project"]["name"]
    with TemporaryDirectory() as temp:
        target = Path(temp) / "venv"
        env = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(target)}
        subprocess.run(
            [*command, "--no-dev", "--refresh-package", name],
            cwd=ROOT,
            env=env,
            check=True,
        )
        env["BABILUS_CONFIG_DIR"] = str(ROOT / "config")
        python = [str(target / "bin" / "python"), "-I"]
        test = ROOT / "packages" / "babilus-shared" / "tests" / "test_install.py"
        subprocess.run([*python, str(test)], cwd=temp, env=env, check=True)
        entry = (
            "from training.fine_tune.runner import run_training"
            if project == "apps/training"
            else "from src.main import app"
        )
        subprocess.run([*python, "-c", entry], cwd=temp, env=env, check=True)


def sync(uv: str, project: str, dev: bool, environment: Path | None) -> None:
    command = [
        uv,
        "sync",
        "--locked",
        "--python",
        "3.11",
        "--no-editable",
        "--project",
        project,
    ]
    if environment is None:
        check_wheel(command, project)
        return

    # Normal runs load the service from its directory and the shared wheel from its venv.
    command.append("--no-install-project")
    if dev:
        command.extend(["--group", "checks"])
        command.extend(["--extra", "dev"])
        if project.startswith("workers/"):
            command.extend(["--group", "worker-tests"])
    else:
        command.append("--no-dev")
    env = os.environ.copy()
    env["UV_PROJECT_ENVIRONMENT"] = str(environment.absolute())
    subprocess.run(command, cwd=ROOT, env=env, check=True)


def main() -> None:
    aliases = {"training": "apps/training"}
    projects = ["tools", *aliases, *aliases.values()]
    projects.extend(
        f"workers/{path.parent.name}" for path in ROOT.glob("workers/*/pyproject.toml")
    )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", choices=sorted(projects))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check-wheel",
        action="store_true",
        help="Check a packaged service in a disposable runtime environment",
    )
    mode.add_argument(
        "--dev", action="store_true", help="Include tests and quality checks"
    )
    parser.add_argument(
        "--environment", type=Path, help="Dedicated target for a container or host"
    )
    args = parser.parse_args()
    args.project = aliases.get(args.project, args.project)
    if args.check_wheel and args.project == "tools":
        parser.error("Tools are not a service wheel")
    if args.check_wheel and args.environment:
        parser.error("--check-wheel uses its own temporary environment")
    target = (
        None if args.check_wheel else args.environment or ROOT / args.project / ".venv"
    )
    with (ROOT / "pyproject.toml").open("rb") as manifest:
        pin = tomllib.load(manifest)["tool"]["uv"]["required-version"]
    uv = shutil.which("uv")
    if uv:
        version = subprocess.run(
            [uv, "--version"], check=True, capture_output=True, text=True
        ).stdout.split()
        if len(version) >= 2 and pin == f"=={version[1]}":
            sync(uv, args.project, args.dev, target)
            return
    # Bootstrap the pinned resolver without changing a developer's toolchain
    # or installing build tools into the production environment.
    requirement = "uv" + pin
    with TemporaryDirectory() as temp:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "--no-deps",
                "--no-cache-dir",
                "--target",
                temp,
                requirement,
            ],
            check=True,
        )
        sync(str(Path(temp) / "bin" / "uv"), args.project, args.dev, target)


if __name__ == "__main__":
    main()
