"""Prepare signed releases and manage compatible single-site cutovers."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from tools.diagnostics.release_inventory import migrations
from tools.lib import deployment, offline, release, rollout
from tools.lib.deployment import ReleaseError

SHARED = (
    "config",
    "data",
    ".env",
    ".job-keys.env",
    "deployment.json",
    ".compose-project",
)


def read_package(path: Path) -> tuple[dict[str, Any], dict[str, bytes]]:
    # A checksum detects damage. Verify the artifact's provenance before execution.
    with zipfile.ZipFile(path) as package:
        names = package.namelist()
        if len(names) != len(set(names)):
            raise ReleaseError("Duplicate package entry")
        metadata = json.loads(package.read("portable.json"))
        if metadata["format"] not in (1, 2) or set(names) != set(metadata["sha256"]) | {
            "portable.json"
        }:
            raise ReleaseError("Unexpected package layout")
        files = {}
        for name, digest in metadata["sha256"].items():
            if not re.fullmatch(r"[a-zA-Z0-9_./-]+", name) or any(
                part in {"", ".", ".."} for part in name.split("/")
            ):
                raise ReleaseError("Invalid package path")
            data = package.read(name)
            if hashlib.sha256(data).hexdigest() != digest:
                raise ReleaseError("Package file checksum mismatch")
            files[name] = data
        files["portable.json"] = package.read("portable.json")
    pins = release.parse_manifest(files["release.env"].decode())
    if (
        pins["SOURCE_COMMIT"] != metadata["source_commit"]
        or files[".release-source"].decode().strip() != pins["SOURCE_COMMIT"]
        or any(
            metadata["images"][r] != pins[deployment.variable(r)] for r in release.ROLES
        )
    ):
        raise ReleaseError("Inconsistent package release")
    return metadata, files


def extract(directory: Path, files: dict[str, bytes]) -> None:
    for name, data in files.items():
        if name == "__main__.py":
            continue
        target = directory / ("defaults" if name.startswith("config/") else "") / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o755 if name.endswith(".sh") else 0o644)
    for name in (*SHARED, ".console-keys.env"):
        (directory / name).symlink_to(Path("../..") / name)


def initialize(
    site: Path,
    stage: Path,
    profile: dict[str, Any],
    remote_env: Path | None,
) -> None:
    (site / "deployment.json").write_text(json.dumps(profile, indent=2) + "\n")
    # A new installation must never attach an existing project's database.
    (site / ".compose-project").write_text(f"babilus-{secrets.token_hex(6)}\n")
    shutil.copytree(stage / "defaults/config", site / "config")
    (site / "config/tenants").mkdir()
    # The unprivileged application must be able to traverse the mounted catalogs.
    for directory, _, _ in os.walk(site / "config"):
        Path(directory).chmod(0o755)
    (site / "data/face").mkdir(parents=True)
    with (site / ".env").open("x") as env:
        os.fchmod(env.fileno(), 0o600)
        env.write(
            f"DEVICE_PROFILE={profile['device_profile']}\n"
            f"PLATFORM_ADMIN_KEY={secrets.token_hex(32)}\n"
            f"POSTGRES_PASSWORD={secrets.token_hex(32)}\n"
            "HOST_DISK_PATHS=/host/root/opt/babilus\n"
            "LLM_MOCK=false\nVLM_MOCK=false\nEMBED_MOCK=false\n"
        )
        if profile["profile"] == "cpu-remote":
            env.write(release.registration(remote_env))
        elif remote_env is not None:
            raise ReleaseError("--remote-env requires cpu-remote")
    # Only fresh sites opted into Console get a new key. An upgrade must
    # retain the original keyring or stop before the release can be selected.
    port = deployment.parse_profile(profile).console_port
    if port is not None:
        subprocess.run(
            [
                sys.executable,
                "-I",
                str(stage / "deploy/install/init-console-keys.py"),
                str(site),
            ],
            check=True,
            capture_output=True,
        )
        with (site / ".console-keys.env").open("a") as file:
            file.write(f"CONSOLE_ORIGIN=http://127.0.0.1:{port}\n")
    subprocess.run(
        [
            sys.executable,
            "-I",
            str(stage / "deploy/install/init-job-keys.py"),
            str(site),
        ],
        check=True,
        capture_output=True,
    )


def active_release(site: Path) -> Path:
    current = site / "current"
    link = os.readlink(current) if current.is_symlink() else ""
    if not re.fullmatch(r"releases/[a-f0-9]{40}", link):
        raise ReleaseError("Expected an existing portable installation")
    return installed_release(site / link)


def installed_release(active: Path) -> Path:
    if (
        active.resolve(strict=True) != active
        or not (active / "portable.json").is_file()
    ):
        raise ReleaseError("Invalid active release")
    for name in SHARED:
        path = active / name
        if not path.is_symlink() or os.readlink(path) != f"../../{name}":
            raise ReleaseError("Changed link to site settings or data")
    if "OPS_CONSOLE_IMAGE" in release.parse_manifest(
        (active / "release.env").read_text(), previous=True
    ):
        raise ReleaseError("The shared-key proxy release requires an offline migration")
    key_link = active / ".console-keys.env"
    if not key_link.is_symlink() or os.readlink(key_link) != "../../.console-keys.env":
        raise ReleaseError("Changed Console keyring link")
    release.verify_release(active.name, active / "release.env")
    if (active / ".release-source").read_text().strip() != active.name:
        raise ReleaseError("Active revision mismatch")
    installed = json.loads((active / "portable.json").read_bytes())
    if installed["format"] not in (1, 2) or installed["source_commit"] != active.name:
        raise ReleaseError("Invalid installed package metadata")
    for name, digest in installed["sha256"].items():
        if name == "__main__.py":
            continue
        path = active / ("defaults" if name.startswith("config/") else "") / name
        if (
            not path.resolve().is_relative_to(active)
            or hashlib.sha256(path.read_bytes()).hexdigest() != digest
        ):
            raise ReleaseError("Installed release files have changed")
    return active


def validate_site(site: Path) -> None:
    for name in SHARED:
        path = site / name
        directory = name in {"config", "data"}
        if path.is_symlink() or not (path.is_dir() if directory else path.is_file()):
            raise ReleaseError("Missing or indirect site settings or data")
    private = [".env", ".job-keys.env"]
    console_keys = site / ".console-keys.env"
    if console_keys.is_symlink():
        raise ReleaseError("Expected the original private Console keyring")
    if (
        deployment.read_profile(site / "deployment.json").console_port
        or console_keys.exists()
    ):
        if not console_keys.is_file():
            raise ReleaseError("Missing Console keyring. Restore it before upgrading")
        private.append(".console-keys.env")
    for name in private:
        info = (site / name).stat()
        if info.st_mode & 0o077 or not info.st_size:
            raise ReleaseError(
                "Private settings and original keyring must be present and private"
            )


def prepare(
    site: Path,
    metadata: dict[str, Any],
    files: dict[str, bytes],
    profile: str | None,
    remote_env: Path | None = None,
    disconnected: bool = False,
    weights: Path | None = None,
    weights_sha256: str | None = None,
) -> None:
    current = None if profile else active_release(site)
    platform = deployment.host_platform()
    releases = site / "releases"
    releases.mkdir(exist_ok=True)
    destination = releases / metadata["source_commit"]
    if shutil.disk_usage(releases).free < 2 * sum(map(len, files.values())):
        raise ReleaseError("Insufficient space to unpack the release")
    with tempfile.TemporaryDirectory(dir=releases, prefix=".stage-") as tmp:
        stage = Path(tmp)
        extract(stage, files)
        if profile:
            settings = json.loads(
                files[f"deploy/profiles/{profile}.json"],
                object_pairs_hook=deployment.unique_fields,
            )
            settings.update(platform=platform, offline=disconnected)
            if disconnected and profile == deployment.LEGACY.name:
                settings["weights_sha256"] = weights_sha256
            elif weights is not None or weights_sha256 is not None:
                raise ReleaseError("Weights require an offline GB10 installation")
            initialize(site, stage, settings, remote_env)
        validate_site(site)
        selected = deployment.read_profile(stage / "deployment.json")
        if platform != selected.platform or platform not in metadata["profiles"].get(
            selected.name, []
        ):
            raise ReleaseError("Deployment profile does not match the host or package")
        history = migrations(stage)
        if (
            len(history) != metadata["schema_version"]
            or deployment.declared_ollama(stage) != metadata["images"]["ollama"]
        ):
            raise ReleaseError("Inconsistent schema or engine pin")
        if current:
            release.verify_release(
                destination.name, stage / "release.env", current / "release.env"
            )
            previous = migrations(current)
            if history[: len(previous)] != previous:
                raise ReleaseError(
                    "Migration history is incompatible with the installed release"
                )
        pins = release.release(stage, stage / "release.env")
        release.deploy(stage, pins, mode="check", profile=selected)
        if selected.offline:
            if profile and not selected.cpu:
                offline.copy_weights(
                    weights,
                    site / "weights",
                    selected.weights_sha256,
                    deployment.site_models(stage, selected.device),
                )
            if current and not (current / "tools/lib/offline.py").is_file():
                raise ReleaseError("Previous release lacks offline rollback support")
            offline.preflight(stage, deployment.resolve(stage, selected, pins))
        if destination.exists() or destination.is_symlink():
            verify_installed(destination, files)
            return
        stage.rename(destination)
        if profile:
            rollout.select(site, destination)


def verify_installed(directory: Path, files: dict[str, bytes]) -> None:
    if (installed_release(directory) / "portable.json").read_bytes() != files[
        "portable.json"
    ]:
        raise ReleaseError("Installed files differ from signed package")


def transition(
    site: Path, args: argparse.Namespace, previous: Path, files: dict[str, bytes]
) -> None:
    validate_site(site)
    old, baseline = read_package(previous)
    source = site / "releases" / old["source_commit"]
    target = site / "releases" / files[".release-source"].decode().strip()
    verify_installed(source, baseline)
    verify_installed(target, files)
    active = active_release(site)
    if active not in (source, target):
        raise ReleaseError("Unexpected active revision")
    if migrations(source) != migrations(target):
        raise ReleaseError(
            "A schema change requires the separate migration and restore procedure"
        )
    profile = deployment.read_profile(site / "deployment.json")
    candidate = json.loads(files["portable.json"])
    if profile.offline and "tools/lib/offline.py" not in baseline:
        raise ReleaseError("Previous release lacks offline rollback support")
    if (
        not profile.permits("up")
        or profile.platform != deployment.host_platform()
        or any(
            profile.platform not in package["profiles"].get(profile.name, [])
            for package in (old, candidate)
        )
    ):
        raise ReleaseError(
            "Deployment profile does not match the host and signed releases"
        )
    rollout.run(site, source, target, active, profile, args)


def execute(
    args: argparse.Namespace,
    metadata: dict[str, Any],
    files: dict[str, bytes],
    previous: Path | None,
) -> None:
    target = args.target
    if target.is_symlink():
        raise ReleaseError("Expected a direct installation directory")
    target = target.resolve()
    if args.action == "install":
        if target.exists() and (not target.is_dir() or any(target.iterdir())):
            raise ReleaseError(
                "New installation requires an empty target. Never replace an existing keyring"
            )
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".babilus-") as tmp:
            site = Path(tmp)
            prepare(
                site,
                metadata,
                files,
                args.profile,
                args.remote_env,
                args.offline,
                args.weights,
                args.weights_sha256,
            )
            site.rename(target)
        print("Release selected. No services started.")
        print(
            "Protect .env and back up the job and Console keyrings separately from the database."
        )
        return
    fd = os.open(target, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.action in ("stage", "upgrade"):
            prepare(target, metadata, files, None)
            print("Release staged. Current selection and running services unchanged.")
        elif previous is not None:
            transition(target, args, previous, files)
        else:
            raise ReleaseError("Missing verified previous package")
    finally:
        os.close(fd)


def main(package: Path, argv: list[str], previous: Path | None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser(
        "info", help="Verify package contents and show release metadata"
    )
    for action in offline.ACTIONS:
        offline.arguments(commands.add_parser(action), action)
    for action in ("check-gpu", "qualify-gpu"):
        gpu = commands.add_parser(
            action, help="Check or exercise a dedicated AMD64 GPU candidate"
        )
        gpu.add_argument(
            "--device", choices=sorted(deployment.CANDIDATES), required=True
        )
        if action == "qualify-gpu":
            gpu.add_argument("--models", type=Path, required=True)
            gpu.add_argument("--model-sha256", required=True)
            gpu.add_argument("--quantization", required=True)
    fresh = commands.add_parser(
        "install", help="Prepare a fresh site without starting services"
    )
    fresh.add_argument(
        "--profile", required=True, choices=("nvidia-single", "cpu-cloud", "cpu-remote")
    )
    fresh.add_argument(
        "--remote-env",
        type=Path,
        help="Private file containing only the seven remote registration settings",
    )
    fresh.add_argument(
        "--offline",
        action="store_true",
        help="Require verified local images for every startup and switch",
    )
    offline.weight_arguments(fresh)
    fresh.add_argument("target", type=Path)
    commands.add_parser(
        "stage", aliases=["upgrade"], help="Prepare only, keep current selected"
    ).add_argument("target", type=Path)
    for action in ("activate", "rollback", "accept"):
        cmd = commands.add_parser(action)
        cmd.add_argument("target", type=Path)
        cmd.add_argument("--ingress-closed", action="store_true", required=True)
        if action != "accept":
            cmd.add_argument("--backup", type=Path, required=True)
            cmd.add_argument("--backup-sha256", required=True)
            cmd.add_argument(
                "--stores-rehearsed",
                action="store_true",
                help="Confirm restore and rollback drills for changed store images",
            )
    args = parser.parse_args(argv)
    try:
        metadata, files = read_package(package)
        if metadata["format"] != 2:
            raise ReleaseError("Expected a signed release with rollout support")
        if args.action == "info":
            print(json.dumps(metadata, indent=2))
            return 0
        if args.action in offline.ACTIONS:
            print(json.dumps(offline.transfer(metadata, files, args), indent=2))
            return 0
        if args.action in ("check-gpu", "qualify-gpu"):
            from tools.lib import gpu_qualification

            print(json.dumps(gpu_qualification.evaluate(files, args), indent=2))
            return 0
        execute(args, metadata, files, previous)
        return 0
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        zipfile.BadZipFile,
        subprocess.SubprocessError,
        ReleaseError,
    ) as exc:
        reason = str(exc) if isinstance(exc, ReleaseError) else type(exc).__name__
        print(f"Package operation failed ({reason})", file=sys.stderr)
        return 1
