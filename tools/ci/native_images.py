"""Run one native BuildKit solve per group. Both Rust targets share their build stage."""

import argparse
import json
import os
import platform
import subprocess
from pathlib import Path

from tools.lib.release import RUST


def groups(builds: list[dict[str, str]]) -> dict[str, list[dict[str, str]]] | None:
    recipes = {b["name"]: b for b in builds}
    roles = list(recipes)
    others = [r for r in roles if r not in RUST]
    batches = [others[i : i + 4] for i in range(0, len(others), 4)]
    rust = [r for r in roles if r in RUST]
    if rust:
        batches.append(rust)
    return (
        {
            "include": [
                {
                    "arch": arch,
                    "runner": runner,
                    "recipes": json.dumps([recipes[role] for role in batch]),
                    "group": batch[0],
                }
                for arch, runner in [
                    ("amd64", "ubuntu-24.04"),
                    ("arm64", "ubuntu-24.04-arm"),
                ]
                for batch in batches
            ]
        }
        if roles
        else None
    )


def bake(
    builds: list[dict[str, str]],
    arch: str,
    output: Path,
    repository: str,
    revision: str,
    *,
    smoke: bool = False,
) -> dict[str, object]:
    recipes = {b["name"]: b for b in builds}
    roles = list(recipes)
    targets: dict[str, dict[str, object]] = {}
    for role in roles:
        recipe = recipes[role]
        targets[role] = {
            "context": recipe["context"],
            "dockerfile": recipe["dockerfile"],
            "args": dict(
                arg.split("=", 1) for arg in recipe["build_args"].splitlines()
            ),
            "platforms": ["linux/" + arch],
            "labels": {
                "org.opencontainers.image.source": repository,
                "org.opencontainers.image.revision": revision,
            },
            "output": [f"type=oci,tar=false,dest={output}/{arch}/{role}"],
            "attest": ["type=provenance,mode=min"],
            # Refresh system packages. Rust uses a new builder per job with pinned bases.
            "no-cache": role not in RUST,
            **({"target": recipe["target"]} if "target" in recipe else {}),
        }
        if smoke:
            targets[role]["output"] = ["type=docker"]
            targets[role]["tags"] = [os.environ[recipe["target"].upper()]]
            del targets[role]["attest"]
    return {"group": {"default": {"targets": roles}}, "target": targets}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rust-smoke", action="store_true")
    args = parser.parse_args()
    arch = os.environ["ARCH"]
    if {"aarch64": "arm64", "x86_64": "amd64"}[platform.machine()] != arch:
        raise SystemExit("Refusing an emulated build")
    output = Path(os.environ["RUNNER_TEMP"]) / "native"
    command = ["docker", "buildx", "bake"]
    if args.rust_smoke:
        builds = [
            {
                "name": role,
                "target": target,
                "context": ".",
                "dockerfile": "apps/gateway/Dockerfile",
                "build_args": "",
            }
            for role, target in RUST.items()
        ]
    else:
        (output / arch).mkdir(parents=True)
        # Bake requires explicit permission for OCI exports outside the checkout.
        command.append(f"--allow=fs.write={output / arch}")
        builds = json.loads(os.environ["RECIPES"])
    spec = bake(
        builds,
        arch,
        output,
        os.environ["GITHUB_SERVER_URL"] + "/" + os.environ["GITHUB_REPOSITORY"],
        os.environ["GITHUB_SHA"],
        smoke=args.rust_smoke,
    )
    subprocess.run(
        [*command, "--file", "-"],
        input=json.dumps(spec),
        text=True,
        check=True,
    )


if __name__ == "__main__":
    main()
