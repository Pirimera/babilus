"""Compare a release plan with optional, read-only observations of a local project."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.lib import deployment, release

REVISION = r"[a-f0-9]{40}"
OPTIONAL = {
    "image-gen": "image-gen-service",
    "tts": "tts-service",
    "console": "console",
    "training": "fine-tune-runner",
}
# Never request the complete container configuration, command, environment or logs.
INSPECT = (
    "["
    + ",".join(
        "{{json " + field + "}}"
        for field in (
            ".Id",
            '(index .Config.Labels "com.docker.compose.service")',
            ".State.Status",
            ".Config.Image",
            '(index .Config.Labels "org.opencontainers.image.revision")',
        )
    )
    + "]"
)


@dataclass(frozen=True)
class Instance:
    identifier: str
    state: str
    image: str
    revision: str | None


def query(*args: str, cwd: Path | None = None) -> str | None:
    """A failed probe supplies no evidence. Do not relay diagnostics or credentials."""
    try:
        result = subprocess.run(
            args,
            cwd=cwd,
            env={"PATH": os.environ.get("PATH", os.defpath), "LC_ALL": "C"},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=True,
        )
        if len(result.stdout) <= 131072:
            return result.stdout.decode("utf-8").strip()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        pass
    return None


def source_revision(root: Path) -> tuple[str, str | None]:
    marker = root / ".release-source"
    if marker.exists():
        commit = marker.read_text(encoding="utf-8").strip()
        if not re.fullmatch(REVISION, commit):
            raise release.ReleaseError("Invalid installed revision")
        return "bundle", commit
    if (root / ".git").exists():
        head = query("git", "rev-parse", "--verify", "HEAD", cwd=root)
        if head and re.fullmatch(REVISION, head):
            return "git", head
    return "unknown", None


def migrations(root: Path) -> list[str]:
    rows: list[str] = []
    for file in sorted((root / "database/migrations").glob("*.sql")):
        version = len(rows) + 1
        if not re.fullmatch(rf"{version:03d}_[a-z0-9_]+\.sql", file.name):
            raise release.ReleaseError("Unexpected migration sequence")
        digest = hashlib.sha256(file.read_text(encoding="utf-8").encode()).hexdigest()
        rows.append(f"{version}|{file.name}|{digest}")
    if not rows:
        raise release.ReleaseError("Missing migration history")
    return rows


def docker(*args: str) -> str | None:
    socket = os.environ.get("DOCKER_HOST", "unix:///var/run/docker.sock")
    if not socket.startswith("unix:///") or os.environ.get("DOCKER_CONTEXT"):
        raise release.ReleaseError("Observation requires a local Docker socket")
    return query("docker", "--host", socket, *args)


def containers(project: str) -> dict[str, list[Instance]]:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", project):
        raise release.ReleaseError("Invalid Compose project")
    output = docker(
        "ps",
        "--all",
        "--no-trunc",
        "--quiet",
        "--filter",
        f"label=com.docker.compose.project={project}",
        "--filter",
        "label=com.docker.compose.oneoff=False",
    )
    if output is None:
        raise release.ReleaseError("Local Docker project could not be read")
    ids = output.splitlines()
    if not ids:
        return {}
    if len(ids) > 128 or not all(re.fullmatch("[a-f0-9]{64}", i) for i in ids):
        raise release.ReleaseError("Unexpected container list")
    raw = docker("container", "inspect", "--format", INSPECT, *ids)
    if not raw:
        raise release.ReleaseError("Container inspection failed")
    found: dict[str, list[Instance]] = {}
    remaining = set(ids)
    for line in raw.splitlines():
        row = json.loads(line)
        if (
            not isinstance(row, list)
            or len(row) != 5
            or not all(isinstance(v, str) for v in row[:4])
        ):
            raise release.ReleaseError("Invalid container metadata")
        identifier, service, state, image, revision = row
        if identifier not in remaining:
            raise release.ReleaseError("Inconsistent container selection")
        remaining.remove(identifier)
        found.setdefault(service, []).append(
            Instance(
                identifier,
                state,
                image,
                revision
                if isinstance(revision, str) and re.fullmatch(REVISION, revision)
                else None,
            )
        )
    if remaining:
        raise release.ReleaseError("Incomplete container inspection")
    return found


def gpus() -> list[dict[str, str]] | None:
    raw = query(
        "/usr/bin/nvidia-smi",
        "--query-gpu=name,driver_version",
        "--format=csv,noheader",
    )
    if not raw or len(raw.splitlines()) > 32:
        return None
    result = []
    for line in raw.splitlines():
        name, _, driver = line.partition(",")
        if not re.fullmatch(
            r"(NVIDIA|Tesla|Quadro|GeForce|TITAN|NVS) [A-Za-z0-9 .()+/_-]{1,90}", name
        ):
            return None
        if not re.fullmatch(r"[0-9]{1,5}(\.[0-9]{1,5}){1,3}", driver.strip()):
            return None
        result.append({"model": name, "driver": driver.strip()})
    return result


def database_history(identifier: str) -> list[str] | None:
    raw = docker(
        "exec",
        "--user",
        "postgres",
        identifier,
        "psql",
        "-X",
        "-w",
        "-qAt",
        "-h",
        "/var/run/postgresql",
        "-U",
        "brain",
        "-d",
        "brain",
        "-v",
        "ON_ERROR_STOP=1",
        "-c",
        "BEGIN READ ONLY; SET LOCAL statement_timeout = '3s'; "
        "SELECT version, filename, checksum FROM public.schema_migrations ORDER BY version; COMMIT;",
    )
    return None if raw is None else raw.splitlines()


def engine(role: str, rust: list[str]) -> str:
    if role in rust:
        return "rust"
    if role in (*release.STORES, "ollama"):
        return role
    if role == "vllm-vlm":
        return "vllm"
    return "nginx" if role in ("ops-console", "console") else "python"


def observed_role(
    role: str,
    image: str | None,
    revision: str | None,
    instances: list[Instance],
) -> dict[str, str | None]:
    if len(instances) != 1:
        return {"status": "multiple" if instances else "absent"}
    item = instances[0]
    # Keep arbitrary tags, registry names and unexpected labels out of the report.
    known: dict[str, str] = {}
    if role == "ollama":
        known["ollama/ollama"] = "ollama"
    elif role == "vllm-vlm":
        known["vllm/vllm-openai"] = "vllm"
    else:
        for registry in (release.REGISTRY, release.LEGACY_REGISTRY):
            known[f"{registry}-{role}"] = engine(role, [])
            if role in release.RUST:
                known[f"{registry}-rust-{role}"] = "rust"
    name, _, digest = item.image.partition("@")
    runtime = known.get(name)
    pinned = runtime is not None and re.fullmatch(release.DIGEST, digest)
    if item.state != "running":
        status = "not_running"
    elif image is None:
        status = "no_reference"
    elif item.image != image:
        status = "image_mismatch"
    elif (
        role not in ("ollama", "vllm-vlm")
        and item.revision
        and item.revision != revision
    ):
        status = "revision_mismatch"
    else:
        status = "image_match"
    return {
        "status": status,
        "runtime": runtime if pinned else None,
        "digest": digest if pinned else None,
        "revision": item.revision,
    }


def inventory(
    root: Path,
    manifest: Path | None,
    project: str | None,
    *,
    profile_file: Path | None = None,
) -> dict[str, Any]:
    source, commit = source_revision(root)
    profile_file = deployment.profile_file(root, profile_file)
    profile = deployment.read_profile(profile_file)
    pins = {}
    plan = "repository_defaults"
    if manifest:
        # Previous bundles pinned the stores outside the manifest. Never fill
        # those gaps with current digests, or use this report to start services.
        pins = release.parse_manifest(
            manifest.read_text(encoding="utf-8"),
            previous=True,
            preview=profile,
        )
        plan = "manifest" if "POSTGRES_IMAGE" in pins else "legacy_manifest"
    revision = pins.get("SOURCE_COMMIT")
    if revision and commit and revision != commit:
        raise release.ReleaseError("Release and local source revisions differ")
    rust = release.rust_roles(pins) if pins else list(release.RUST)
    # Keep the original unprofiled inventory usable without a site catalog or PyYAML.
    selected = deployment.resolve(root, profile, pins) if profile_file else None
    required = profile.required
    history = migrations(root)
    instances = containers(project) if project is not None else None
    schema: dict[str, Any] = {
        "expected_version": len(history),
        "observed_version": None,
        "matches": None,
    }
    roles = []
    services = {**release.SERVICES, "ollama": "ollama", **OPTIONAL}
    if profile.vision_engine == "vllm":
        services["vllm-vlm"] = "vllm-vlm"
    for role, service in services.items():
        if selected:
            image = selected.images.get(service)
        elif role == "ollama":
            image = deployment.declared_ollama(root)
        else:
            image = pins.get(release.variable(role))
        observed = None
        if instances is not None:
            items = instances.get(service, [])
            observed = observed_role(role, image, revision, items)
            if role == "postgres" and commit and observed["status"] == "image_match":
                actual = database_history(items[0].identifier)
                if actual is not None:
                    schema["matches"] = actual == history
                    if actual and re.fullmatch(r"[0-9]{1,6}\|.*", actual[-1]):
                        schema["observed_version"] = int(actual[-1].split("|")[0])
        roles.append(
            {
                "role": role,
                "service": service,
                "required": service in required,
                "planned_runtime": engine(role, rust),
                "planned_image": image,
                "observed": observed,
            }
        )
    return {
        "source": source,
        "source_commit": commit,
        "manifest_commit": revision,
        "plan": plan,
        "deployment_profile": profile.name,
        "offline": profile.offline,
        "profiles": list(profile.compose_profiles),
        "layers": profile.layers(),
        "observed_at": datetime.now(UTC).isoformat() if instances is not None else None,
        "architecture": platform.machine() if instances is not None else None,
        "nvidia": gpus() if instances is not None else None,
        "schema": schema,
        "roles": roles,
        "production_approval": "not_assessed",
    }


def table(report: dict[str, Any]) -> str:
    lines = [
        f"Plan {report['plan']}   Profile {report['deployment_profile']}   Offline {report['offline']}   Source {report['source_commit'] or 'unknown'}",
        f"Manifest {report['manifest_commit'] or 'unknown'}   Observed {report['observed_at'] or 'unknown'}",
        "",
        f"{'Role':<16} {'Required':<10} {'Plan':<11} {'Observed':<11} {'Revision':<14} Status",
    ]
    for row in report["roles"]:
        actual = row["observed"] or {}
        lines.append(
            f"{row['role']:<16} {'yes' if row['required'] else 'no':<10} "
            f"{row['planned_runtime']:<11} {actual.get('runtime') or 'unknown':<11} "
            f"{(actual.get('revision') or 'unknown')[:12]:<14} "
            f"{actual.get('status', 'not_observed')}"
        )
    if report["observed_at"]:
        devices = ", ".join(
            f"{gpu['model']} (driver {gpu['driver']})" for gpu in report["nvidia"] or []
        )
        lines.append(
            f"\nArchitecture {report['architecture'] or 'unknown'}   NVIDIA {devices or 'unknown'}"
        )
    schema = report["schema"]
    match = schema["matches"] if schema["matches"] is not None else "unknown"
    lines.extend(
        [
            "",
            f"Schema expected {schema['expected_version']}   Observed {schema['observed_version'] or 'unknown'}   History match {match}",
            "Production approval not assessed",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, help="Deployment profile JSON")
    parser.add_argument(
        "--release",
        type=Path,
        help="Release manifest (default: release.env if present)",
    )
    parser.add_argument(
        "--observe",
        metavar="PROJECT",
        help="Read a local Compose project, schema history and NVIDIA model/driver",
    )
    parser.add_argument(
        "--table",
        action="store_true",
        help="Print a compact role matrix instead of JSON",
    )
    args = parser.parse_args()
    try:
        manifest = args.release
        default = release.ROOT / "release.env"
        if manifest is None and default.exists():
            manifest = default
        data = inventory(
            release.ROOT, manifest, args.observe, profile_file=args.profile
        )
    except (OSError, ValueError, release.ReleaseError) as exc:
        reason = (
            str(exc) if isinstance(exc, release.ReleaseError) else type(exc).__name__
        )
        print(f"Inventory unavailable ({reason})", file=sys.stderr)
        return 1
    print(table(data) if args.table else json.dumps(data, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
