"""Guarded application replacement for a single portable site. Never migrate or replace stores."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tools.diagnostics import release_inventory as inventory
from tools.lib import deployment, release
from tools.lib.deployment import Profile, ReleaseError

PROTECTED = {"postgres", "redis", "ollama"}
CONTROL = {"gateway", "job-consumer"}
# Match the durable drain used by the gateway, including undelivered callbacks.
OUTSTANDING = (
    "BEGIN READ ONLY; SET LOCAL statement_timeout = '3s'; "
    "SELECT (SELECT count(*) FROM jobs WHERE status IN ('queued','processing'))"
    " + (SELECT count(*) FROM job_deliveries WHERE state='pending'); COMMIT;"
)


def select(site: Path, destination: Path) -> None:
    with tempfile.TemporaryDirectory(dir=site, prefix=".select-") as switch:
        pointer = Path(switch) / "current"
        pointer.symlink_to(destination.relative_to(site))
        pointer.replace(site / "current")


def record(site: Path, state: dict[str, Any], phase: str) -> None:
    state["phase"] = phase
    state["updated_at"] = datetime.now(UTC).isoformat()
    with tempfile.TemporaryDirectory(dir=site) as tmp:
        path = Path(tmp) / "report"
        with path.open("w") as file:
            os.fchmod(file.fileno(), 0o600)
            json.dump(state, file, indent=2)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        path.replace(site / ".rollout.json")
    fd = os.open(site, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def verify_backup(path: Path, expected: str) -> None:
    if (
        path.is_symlink()
        or not path.is_file()
        or not path.stat().st_size
        or path.stat().st_mode & 0o077
    ):
        raise ReleaseError("Provide a private, nonempty backup file")
    with path.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != expected:
            raise ReleaseError("Backup checksum mismatch")


class Stack:
    def __init__(self, root: Path, profile: Profile):
        self.root = root
        self.pins = release.release(root, root / "release.env")
        self.plan = deployment.resolve(root, profile, self.pins)
        self.project = deployment.project_name(root)
        self.base, self.env = release.compose_context(root, self.pins, self.plan)
        self.remote = release.verify_config(
            self.compose("config", "--format", "json"),
            self.pins,
            native=False,
            plan=self.plan,
            root=root,
        )

    def compose(self, *command: str) -> str:
        return subprocess.run(
            [*self.base, *command],
            cwd=self.root,
            env=self.env,
            check=True,
            text=True,
            capture_output=True,
            stdin=subprocess.DEVNULL,
        ).stdout

    def inspect(
        self,
        *,
        partial: bool = False,
        maintenance: bool = True,
        alternate: Stack | None = None,
        volumes: dict[str, str] | None = None,
    ) -> tuple[dict[str, str], set[str]]:
        observed = inventory.containers(self.project)
        if set(observed) - self.plan.images.keys():
            raise ReleaseError("Unexpected services in this project")
        changed = set()
        identities = {}
        for name, image in self.plan.images.items():
            if partial and name not in PROTECTED:
                continue
            instances = observed.get(name, [])
            if len(instances) != 1 or instances[0].state != "running":
                raise ReleaseError(f"Unexpected container or image for {name}")
            if instances[0].image != image:
                if (
                    name not in release.STORES
                    or alternate is None
                    or instances[0].image != alternate.plan.images[name]
                ):
                    raise ReleaseError(f"Unexpected container image for {name}")
                changed.add(name)
        postgres = observed["postgres"][0].identifier
        for role, mount, volume in (
            ("postgres", "/var/lib/postgresql/data", "postgres_data"),
            ("redis", "/data", None),
            ("ollama", "/root/.ollama", "ollama_data"),
        ):
            if role not in observed:
                continue
            template = (
                '{{range .Mounts}}{{if eq .Destination "'
                + mount
                + '"}}{{.Name}}{{end}}{{end}}'
            )
            identity = inventory.docker(
                "container",
                "inspect",
                "--format",
                template,
                observed[role][0].identifier,
            )
            if (
                not identity
                or (volume and identity != f"{self.project}_{volume}")
                or (
                    role == "redis"
                    and not re.fullmatch("[a-zA-Z0-9_.-]{1,128}", identity)
                )
            ):
                raise ReleaseError(f"Unexpected {role} volume")
            identities[role] = identity
        if volumes is not None and identities != volumes:
            raise ReleaseError("Volume identity changed during rollout")
        if inventory.database_history(postgres) != inventory.migrations(self.root):
            raise ReleaseError("Live database history differs from the signed release")
        flag = inventory.docker(
            "exec",
            observed["redis"][0].identifier,
            "redis-cli",
            "--raw",
            "GET",
            "platform:maintenance_mode",
        )
        if flag != ("true" if maintenance else "false"):
            raise ReleaseError("Unexpected maintenance state")
        count = inventory.docker(
            "exec",
            "--user",
            "postgres",
            postgres,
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
            OUTSTANDING,
        )
        if count != "0":
            raise ReleaseError("Drain pending jobs and deliveries before continuing")

        return identities, changed

    def check_images(self) -> None:
        if self.plan.profile.offline:
            from tools.lib.offline import preflight

            preflight(self.root, self.plan)
            return
        # Rollback must also be possible after losing registry access.
        images = [str(image) for image in self.plan.images.values()]
        ids = inventory.docker("image", "inspect", "--format", "{{.Id}}", *images)
        if (
            not ids
            or len(ids.splitlines()) != len(images)
            or not all(
                re.fullmatch("sha256:[a-f0-9]{64}", value) for value in ids.splitlines()
            )
        ):
            raise ReleaseError("Cache the pinned release images before the switch")

    def replace(self, other: Stack, volumes: dict[str, str]) -> None:
        # Do not let Compose traverse depends_on and recreate the database or queue.
        self.compose("stop", "job-consumer")
        self.compose("stop", "gateway")
        _, stores = self.inspect(partial=True, alternate=other, volumes=volumes)
        if (
            "redis" in stores
            and self.compose(
                "exec", "-T", "redis", "redis-cli", "--raw", "SAVE"
            ).strip()
            != "OK"
        ):
            raise ReleaseError("Redis snapshot failed")
        workers = sorted(self.plan.images.keys() - PROTECTED - CONTROL)
        for batch in (sorted(stores), workers, ["gateway"], ["job-consumer"]):
            if batch:
                self.compose(
                    "up",
                    "-d",
                    "--no-build",
                    "--no-deps",
                    "--pull",
                    "never",
                    "--wait",
                    "--wait-timeout",
                    "180",
                    *batch,
                )
                if set(batch) == stores:
                    self.inspect(partial=True, volumes=volumes)
        self.inspect(volumes=volumes)


def run(
    site: Path,
    source: Path,
    target: Path,
    active: Path,
    profile: Profile,
    args: argparse.Namespace,
) -> None:
    old, new = Stack(source, profile), Stack(target, profile)
    if old.plan.images.get("ollama") != new.plan.images.get("ollama"):
        raise ReleaseError("Ollama changes require separate model maintenance")
    stores = {
        name
        for name in release.STORES
        if old.plan.images[name] != new.plan.images[name]
    }
    if stores and args.action != "accept" and not args.stores_rehearsed:
        raise ReleaseError(
            "Changed store images require a rehearsed upgrade and restore"
        )
    journal = site / ".rollout.json"
    state: dict[str, Any] = json.loads(journal.read_bytes()) if journal.exists() else {}
    pair: dict[str, Any] = {
        "previous": source.name,
        "candidate": target.name,
        "project": old.project,
        "profile": profile.name,
        "platform": profile.platform,
        "schema_version": len(inventory.migrations(source)),
    }
    if profile.offline:
        pair["offline"] = True
    if state and state.get("offline", False) != profile.offline:
        raise ReleaseError("Offline setting differs from the rollout record")
    if args.action == "activate":
        if active != source or (
            state
            and (
                state["phase"] != "accepted"
                or state["selected"] != active.name
                or state["project"] != old.project
            )
        ):
            raise ReleaseError("Expected the previous release and no pending rollout")
        chosen = new
        if state:
            pair["volumes"] = state["volumes"]
        state = pair.copy()
    else:
        if not state or any(state[k] != v for k, v in pair.items()):
            raise ReleaseError("Rollout record does not match the signed release pair")
        if args.action == "accept":
            if (
                state["phase"] != "awaiting_acceptance"
                or state["selected"] != active.name
            ):
                raise ReleaseError("No matching rollout awaiting acceptance")
            chosen = new if active == target else old
            chosen.inspect(maintenance=False, volumes=state["volumes"])
            release.deploy(active, chosen.pins, profile=profile, mode="verify-running")
            record(site, state, "accepted")
            print(
                "Running release verified. Review tenant evidence before reopening traffic."
            )
            return
        if state["phase"] not in (
            "switching",
            "recovery_required",
            "accepted",
            "awaiting_acceptance",
        ):
            raise ReleaseError("Unknown rollout state")
        if state["phase"] in ("accepted", "awaiting_acceptance") and active != target:
            raise ReleaseError("Already on the previous release")
        chosen = old

    verify_backup(args.backup, args.backup_sha256)
    if chosen.remote:
        release.verify_remote(chosen.remote)
    # Interrupted switches can leave either signed store image in use.
    recovering = args.action == "rollback"
    volumes, _ = old.inspect(
        partial=recovering,
        alternate=new if recovering else None,
        volumes=state.get("volumes"),
    )
    state["volumes"] = volumes
    old.check_images()
    if not recovering:
        if not profile.offline:
            chosen.compose(
                "pull", *sorted((chosen.plan.images.keys() - PROTECTED) | stores)
            )
        chosen.check_images()
    for service in ("gateway", "job-consumer"):
        chosen.compose(
            "run", "--rm", "--no-deps", "--pull", "never", service, "--check"
        )
    old.inspect(
        partial=recovering, alternate=new if recovering else None, volumes=volumes
    )
    state.pop("switch_seconds", None)
    state.update(
        action=args.action, backup_sha256=args.backup_sha256, selected=active.name
    )
    record(site, state, "switching")
    start = time.monotonic()
    try:
        chosen.replace(new if recovering else old, volumes)
        select(site, chosen.root)
        state.update(
            selected=chosen.root.name, switch_seconds=round(time.monotonic() - start, 3)
        )
        record(site, state, "awaiting_acceptance")
    except (OSError, ValueError, subprocess.SubprocessError, ReleaseError) as exc:
        record(site, state, "recovery_required")
        raise ReleaseError(
            "Switch failed. Keep ingress closed and run signed rollback"
        ) from exc
    print(
        "Services switched under maintenance. Verify readiness with accept before opening traffic."
    )
