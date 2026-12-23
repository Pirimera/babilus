"""Build clean worker and training test stages or emit the CI matrices."""

import argparse
import json
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def image(name: str, dockerfile: str, *args: str, context: str = ".") -> dict[str, str]:
    return {
        "name": name,
        "context": context,
        "dockerfile": dockerfile,
        "build_args": "".join(f"{arg}\n" for arg in args),
    }


def matrices(
    workers: Path,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    metadata = yaml.safe_load(
        (workers / "worker-images.yaml").read_text(encoding="utf-8")
    )
    projects = {path.parent.name for path in workers.glob("*/pyproject.toml")}
    if not isinstance(metadata, dict) or set(metadata) != projects:
        raise ValueError(
            f"worker-images.yaml must match worker projects: {sorted(projects)}"
        )
    tests = [
        {
            "name": name,
            "project": f"workers/{name}",
            "packages": worker.get("apt_packages", ""),
        }
        for name, worker in metadata.items()
    ]
    tests.append({"name": "training", "project": "apps/training", "packages": ""})
    images = {
        name: image(
            name,
            "workers/Dockerfile",
            f"WORKER={name}",
            f"PORT={worker['port']}",
            f"SERVICE_NAME={worker['service_name']}",
            f"APT_PACKAGES={worker.get('apt_packages', '')}",
        )
        for name, worker in metadata.items()
    }
    images["training"] = image("training", "apps/training/Dockerfile")

    builds = [
        dict(image("gateway", "apps/gateway/Dockerfile"), target="gateway"),
        dict(image("job-consumer", "apps/gateway/Dockerfile"), target="consumer"),
        image("ops-console", "apps/ops-console/Dockerfile"),
        image("console", "apps/console/Dockerfile"),
        image("postgres", "Dockerfile", context="./deploy/images/postgres"),
        image("valkey", "Dockerfile", context="./deploy/images/valkey"),
        *images.values(),
    ]
    return tests, builds


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--github", action="store_true", help="Emit GitHub job outputs")
    parser.add_argument("roles", nargs="*", help="Workers or training (default all)")
    args = parser.parse_args(argv)
    try:
        tests, builds = matrices(ROOT / "workers")
    except (ValueError, KeyError, yaml.YAMLError) as exc:
        parser.error(str(exc))
    if args.github:
        if args.roles:
            parser.error("--github always emits the complete matrices")
        print("tests=" + json.dumps({"include": tests}))
        print("builds=" + json.dumps({"include": builds}))
        return

    projects = {test["name"] for test in tests}
    images = {build["name"]: build for build in builds if build["name"] in projects}
    unknown = set(args.roles) - images.keys()
    if unknown:
        parser.error(f"unknown test roles: {sorted(unknown)}")
    for role in args.roles or images:
        build = images[role]
        command = [
            "docker",
            "buildx",
            "build",
            "--progress=plain",
            "--no-cache",
            "--output=type=cacheonly",
            "--target",
            "test",
            "-f",
            build["dockerfile"],
        ]
        for arg in build["build_args"].splitlines():
            command.extend(["--build-arg", arg])
        subprocess.run([*command, build["context"]], cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
