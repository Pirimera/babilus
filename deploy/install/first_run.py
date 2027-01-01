"""Prepare a new, private Babilus site with Console from a signed release."""

import argparse
import hashlib
import importlib.util
import json
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TRUST = Path(__file__).resolve().parent
LAUNCH = "current/tools/release/production-stack-up.sh"


def prepare(args: argparse.Namespace, site: Path) -> dict[str, str]:
    package = args.package.resolve()
    if package.parent == TRUST:
        raise ValueError(
            "Keep the trusted launcher separate from the release download."
        )
    revision = (TRUST / "revision").read_text().strip()
    checksum = package.with_name(package.name + ".sha256").read_text().split()
    if checksum != [hashlib.sha256(package.read_bytes()).hexdigest(), "babilus.pyz"]:
        raise ValueError("Checksum mismatch. Obtain the three matching release files.")
    # Only the independently trusted launcher may load the archive. It verifies
    # the signature and expected revision before importing any package code.
    subprocess.run(
        [
            sys.executable,
            "-I",
            TRUST / "babilusctl.py",
            "--signers",
            TRUST / "allowed_signers",
            "--revision",
            revision,
            "--package",
            package,
            "install",
            "--profile",
            args.profile,
            *(["--remote-env", args.remote_env] if args.remote_env else []),
            site,
        ],
        check=True,
    )
    profile = site / "deployment.json"
    settings = json.loads(profile.read_text())
    settings.update(gateway_port=args.gateway_port, web_console_port=args.console_port)
    profile.write_text(json.dumps(settings, indent=2) + "\n")
    keys = site / ".console-keys.env"
    if not keys.exists():
        subprocess.run(
            [
                sys.executable,
                "-I",
                site / "current/deploy/install/init-console-keys.py",
                site,
            ],
            check=True,
        )
    # cpu-remote includes a default origin. Keep its generated keyring intact.
    lines = [
        s for s in keys.read_text().splitlines() if not s.startswith("CONSOLE_ORIGIN=")
    ]
    lines.append(f"CONSOLE_ORIGIN=http://127.0.0.1:{args.console_port}")
    keys.write_text("\n".join(lines) + "\n")
    subprocess.run([site / LAUNCH, "check"], check=True)
    if args.profile != "nvidia-single":
        return {}
    # Resolve both model tags and licenses from the verified release itself.
    sys.path.insert(0, str(site / "current"))
    try:
        deployment = importlib.import_module("tools.lib.deployment")
        return dict(
            deployment.site_models(site / "current", settings["device_profile"])
        )
    finally:
        sys.path.pop(0)


def start(launch: Path, models: dict[str, str]) -> None:
    if models:
        compose = [str(launch), "compose"]
        subprocess.run([*compose, "up", "-d", "--no-build", "ollama"], check=True)
        ollama = [*compose, "exec", "-T", "ollama", "ollama"]
        for _ in range(30):
            if (
                subprocess.run(
                    [*ollama, "list"], check=False, capture_output=True, timeout=10
                ).returncode
                == 0
            ):
                break
            time.sleep(1)
        else:
            raise RuntimeError("Ollama did not become ready")
        for tag in models:
            subprocess.run([*ollama, "pull", tag], check=True)
    for mode in ("up", "verify-running"):
        subprocess.run([launch, mode], check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "target", type=Path, help="New directory under a private parent"
    )
    parser.add_argument(
        "--profile", required=True, choices=("cpu-cloud", "cpu-remote", "nvidia-single")
    )
    parser.add_argument(
        "--remote-env", type=Path, help="Private settings for cpu-remote"
    )
    parser.add_argument("--package", type=Path, default=Path("babilus.pyz"))
    parser.add_argument("--gateway-port", type=int, default=3080)
    parser.add_argument("--console-port", type=int, default=3091)
    parser.add_argument(
        "--start",
        action="store_true",
        help="Pull images and GB10 model weights, start and verify the new site",
    )
    args = parser.parse_args()
    if (
        not sys.flags.isolated
        or sys.version_info < (3, 11)
        or not sys.platform.startswith("linux")
    ):
        parser.error("Use python3 -I on Linux with Python 3.11 or newer")
    if not importlib.util.find_spec("yaml"):
        parser.error("Install PyYAML for the isolated Python interpreter")
    if (args.profile == "cpu-remote") != bool(args.remote_env):
        parser.error("Supply --remote-env only and always for cpu-remote")
    ports = {args.gateway_port, args.console_port}
    if len(ports) != 2 or not all(1 <= port <= 65535 for port in ports):
        parser.error("Choose two different ports between 1 and 65535")
    target = args.target.absolute()
    if target.is_symlink() or target.exists():
        parser.error(
            "Choose a new directory. Existing installations require the upgrade procedure."
        )
    if not target.parent.is_dir() or target.parent.stat().st_mode & 0o022:
        parser.error("Choose an existing parent directory writable only by its owner")
    for tool in ("bash", "ssh-keygen", "docker"):
        if not shutil.which(tool):
            parser.error(f"Missing prerequisite: {tool}")

    launch = target / LAUNCH
    command = shlex.quote(str(launch))
    try:
        subprocess.run(["docker", "compose", "version"], check=True)
        with tempfile.TemporaryDirectory(
            dir=target.parent, prefix=".first-run-"
        ) as tmp:
            site = Path(tmp) / "site"
            models = prepare(args, site)
            site.rename(target)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        if isinstance(exc, OSError):
            parser.error(f"Cannot access required file or directory: {exc.filename}")
        if isinstance(exc, ValueError):
            parser.error(str(exc))
        parser.error(
            "Preparation failed. Check Compose, release trust and profile settings."
        )

    print(f"Prepared {args.profile} in {target}. Keep the original keyrings safe.")
    if args.profile == "cpu-cloud":
        print("Cloud inference requires a provider key in .env and workspace grants.")
    for tag, license_name in models.items():
        print(f"Required Ollama model: {tag} ({license_name})")
    if args.start:
        try:
            start(launch, models)
        except (OSError, RuntimeError, subprocess.SubprocessError):
            print(
                f"Startup incomplete. Keep this site and its keys. Inspect: {command} compose ps",
                file=sys.stderr,
            )
            return 1
        print("Startup verified.")
    else:
        if models:
            print("After reviewing model licenses, prepare the weights before startup:")
            print(f"{command} compose up -d --no-build ollama")
            for tag in models:
                print(
                    f"{command} compose exec -T ollama ollama pull {shlex.quote(tag)}"
                )
        print(f"To start and verify: {command} up && {command} verify-running")
    print(
        f"After startup, create the first administrator in a private terminal:\n"
        f"{command} compose exec gateway babilus-gateway console-setup admin\n"
        f"Console http://127.0.0.1:{args.console_port}/  Status /status\n"
        f"API http://127.0.0.1:{args.gateway_port}/"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
