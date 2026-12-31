"""Prepare portable images off site and enforce offline prerequisites on site."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from tools.lib import deployment as dp
from tools.lib.deployment import ReleaseError
from tools.lib.gpu_qualification import verify_store
from tools.lib.image_archive import rebuild

LICENSES = {
    "postgres": "PostgreSQL License",
    "valkey": "Valkey 8.1 - BSD-3-Clause (confirm version in release SBOM)",
    "ollama": "MIT",
}
ACTIONS = ("offline-info", "export-images", "import-images")


def arguments(parser: argparse.ArgumentParser, action: str) -> None:
    parser.add_argument("--profile", required=True, choices=(*dp.CPU, dp.LEGACY.name))
    parser.add_argument("--platform", required=True, choices=dp.PLATFORMS)
    parser.add_argument(
        "--console", action=argparse.BooleanOptionalAction, default=None
    )
    if action != "import-images":
        parser.add_argument(
            "--mirror", help="Approved registry hostname[:port]/namespace"
        )
    if action == "offline-info":
        weight_arguments(parser)
    else:
        parser.add_argument("archive", type=Path)


def weight_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--weights", type=Path, help="Absolute path to the GB10 weights directory"
    )
    parser.add_argument(
        "--weights-sha256", help="Independently approved SHA-256 of digests.json"
    )


def weights(
    directory: Path | None, approved: str | None, tags: Iterable[str]
) -> tuple[dict[str, str], set[Path]]:
    """Report every missing or invalid model, including any missing referenced blob."""
    statuses = {}
    paths: set[Path] = set()
    for tag in tags:
        if directory is None:
            statuses[tag] = "missing"
            continue
        try:
            approval = directory / "digests.json"
            if (
                approval.resolve(strict=True) != approval
                or not approval.is_file()
                or approval.stat().st_size > 4096
            ):
                raise ReleaseError("Invalid model approvals")
            raw = approval.read_bytes()
            if hashlib.sha256(raw).hexdigest() != approved:
                statuses[tag] = "unapproved"
                continue
            pins = json.loads(raw, object_pairs_hook=dp.unique_fields)
            paths.update(verify_store(directory / "models", tag, pins[tag]))
            paths.add(approval)
            statuses[tag] = "verified"
        except (FileNotFoundError, KeyError):
            statuses[tag] = "missing"
        except (OSError, RuntimeError, TypeError, ValueError, AttributeError):
            statuses[tag] = "invalid"
    return statuses, paths


def require_weights(
    directory: Path | None, approved: str | None, tags: Iterable[str]
) -> set[Path]:
    statuses, paths = weights(directory, approved, tags)
    failed = [
        f"{name} ({state})" for name, state in statuses.items() if state != "verified"
    ]
    if failed:
        raise ReleaseError("Required model weights: " + ", ".join(failed))
    return paths


def copy_weights(
    source: Path | None, destination: Path, approved: str | None, tags: Iterable[str]
) -> None:
    paths = require_weights(source, approved, tags)
    assert source is not None
    if shutil.disk_usage(destination.parent).free < sum(
        p.stat().st_size for p in paths
    ):
        raise ReleaseError("Insufficient space for verified model weights")
    for path in paths:
        target = destination / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)


def source_ref(pin: str, mirror: str | None) -> str:
    if mirror is None:
        return pin
    label = r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?"
    match = re.fullmatch(
        rf"(?:localhost|{label}(?:\.{label})+|{label}(?=:))(?::([1-9][0-9]{{0,4}}))?"
        r"(?:/[a-z0-9]+(?:[._-][a-z0-9]+)*)+",
        mirror,
    )
    if not match or int(match[1] or 443) > 65535:
        raise ReleaseError("Expected mirror host[:port]/namespace without credentials")
    return mirror + "/" + pin.rsplit("/", 1)[1]


def docker(*args: str) -> str:
    host = os.environ.get("DOCKER_HOST", "unix:///var/run/docker.sock")
    if not host.startswith("unix:///") or os.environ.get("DOCKER_CONTEXT"):
        raise ReleaseError("Offline operations require a local Docker socket")
    try:
        return subprocess.run(
            ["docker", "--host", host, "image", *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except subprocess.CalledProcessError as exc:
        raise ReleaseError(
            f"Docker image {args[0]} failed. Check local images, platform and containerd store"
        ) from exc


def cached(images: list[str], platform: str) -> None:
    rows = docker(
        "inspect",
        "--format",
        "{{.Os}}/{{.Architecture}} {{json .RepoDigests}}",
        *images,
    )
    for image, row in zip(images, rows.splitlines(), strict=True):
        arch, _, digests = row.partition(" ")
        if arch != platform or image not in [
            d.removeprefix("docker.io/") for d in json.loads(digests)
        ]:
            raise ReleaseError(
                "Offline image digest or platform differs from the signed release"
            )


def preflight(root: Path, plan: dp.Plan) -> None:
    if not plan.portable:
        raise ReleaseError("Offline deployment requires a signed portable installation")
    if plan.model and plan.vision_model:
        require_weights(
            root.parents[1] / "weights",
            plan.profile.weights_sha256,
            (plan.model, plan.vision_model),
        )
    cached([str(ref) for ref in plan.images.values()], plan.profile.platform)


def transfer(
    metadata: dict[str, Any], files: dict[str, bytes], args: argparse.Namespace
) -> dict[str, Any]:
    name, platform = args.profile, args.platform
    if platform not in metadata["profiles"].get(name, []):
        raise ReleaseError("Profile and platform do not match the signed release")
    settings = json.loads(
        files[f"deploy/profiles/{name}.json"], object_pairs_hook=dp.unique_fields
    )
    settings["platform"] = platform
    if args.console is not None:
        settings.pop("console_port", None)
        if args.console:
            settings["web_console_port"] = 3091
        else:
            settings.pop("web_console_port", None)
    profile = dp.parse_profile(settings)
    if profile.name != name or profile.qualification:
        raise ReleaseError("Expected a supported installation profile")
    local = not profile.cpu
    roles = list(profile.roles)
    if local:
        roles.append("ollama")
    images = {role: metadata["images"][role] for role in roles}
    pins = list(images.values())
    report: dict[str, Any] = {
        "source_commit": metadata["source_commit"],
        "profile": name,
        "platform": platform,
        "images": images,
        "licenses": {
            "babilus": "Apache-2.0",
            **{k: v for k, v in LICENSES.items() if k in images},
        },
        "review": "Check each image SBOM, bundled dependencies and model notices before transfer",
    }
    if args.action == "import-images":
        if dp.host_platform() != platform:
            raise ReleaseError("Import on the target Linux architecture")
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = Path(tmp) / "approved.tar"
            rebuild(args.archive, snapshot, pins, platform)
            docker("load", "--input", str(snapshot))
        cached(pins, platform)
        return report

    sources = {k: source_ref(v, args.mirror) for k, v in images.items()}
    report["sources"] = sources
    if args.action == "offline-info":
        if (args.weights is not None or args.weights_sha256 is not None) and not local:
            raise ReleaseError("CPU profiles use external inference")
        report["weights"] = {}
        if local:
            models = dp.local_models(
                files["config/devices/profiles.yaml"].decode(),
                files["config/models/registry.yaml"].decode(),
                profile.device,
            )
            states, _ = weights(args.weights, args.weights_sha256, models)
            report["weights"] = {
                tag: {"license": models[tag], "status": state}
                for tag, state in states.items()
            }
        return report

    # Only export-images may contact a registry. Never retry against a different one.
    with tempfile.TemporaryDirectory(dir=args.archive.parent) as tmp:
        raw, result = Path(tmp) / "raw.tar", Path(tmp) / "images.tar"
        if args.archive.exists() or args.archive.is_symlink():
            raise ReleaseError("Choose a new archive path")
        for ref in sources.values():
            docker("pull", "--platform", platform, ref)
        docker("save", "--output", str(raw), *sources.values())
        rebuild(raw, result, pins, platform)
        os.link(result, args.archive)
    return report
