"""Plan read-only CI from the complete Git diff. Release still checks every role, including reused images."""

import argparse
import json
import re
import subprocess


def changed_paths(base: str) -> list[str] | None:
    # A new branch or a force push can leave the previous commit unreachable.
    if (
        not re.fullmatch("[0-9a-f]{40}", base)
        or subprocess.run(
            ["git", "cat-file", "-e", base + "^{commit}"],
            check=False,
            stderr=subprocess.DEVNULL,
        ).returncode
    ):
        return None
    # Include both sides of renames and never split paths on whitespace.
    names = subprocess.check_output(
        ["git", "diff", "--no-renames", "--name-only", "-z", base, "HEAD"]
    )
    return [p.decode(errors="surrogateescape") for p in names.split(b"\0") if p]


def documentation(path: str) -> bool:
    # Markdown in packs and Rust license notices is part of the runtime inputs.
    return (
        path != "DEPENDENCIES.md"
        and path.endswith(".md")
        and (
            "/" not in path
            or path.startswith(("docs/", ".agents/", ".github/"))
            or path.endswith(("/README.md", "/README.en.md"))
            and not path.startswith("capabilities/")
        )
    )


def plan(paths: list[str] | None, mode: str) -> dict[str, object]:
    from tools.ci.python_images import ROOT, matrices

    tests, builds = matrices(ROOT / "workers")
    all_roles = {item["name"] for item in builds}
    python_roles = {item["name"] for item in tests}
    workers = python_roles - {"training"}
    roles: set[str] = set()
    gateway = native = console = False
    code = [p for p in paths or [] if not documentation(p)]
    full = paths is None or mode == "release"

    for path in code:
        # These are exercised by the workflow and config tests in lint-test.
        if path.startswith("tools/ci/test_") and path.endswith(".py"):
            continue
        if path.startswith("workers/"):
            worker = path.split("/")[1]
            roles.update({worker} if worker in workers else workers)
            # The gateway suite records the engine requests of this worker.
            gateway |= worker == "llm"
        elif path.startswith("apps/training/"):
            roles.add("training")
            gateway = True  # feedback export integration
        elif path.startswith("apps/ops-console/"):
            roles.add("ops-console")
        elif path.startswith(
            ("apps/console/", "packages/publikit/", "brand/")
        ) or path in (
            "package.json",
            "bun.lock",
            "bunfig.toml",
            "tools/dev/sync-publikit.py",
        ):
            console = True
            roles.add("console")
        elif path.startswith(("deploy/images/postgres/", "deploy/images/valkey/")):
            roles.add(path.split("/")[2])
            # The Rust image check also starts both stores and upgrades older data.
            gateway = native = True
        elif path.startswith(
            (
                "contracts/",
                "database/",
                "apps/gateway/",
                "apps/job-consumer/",
                "packages/babilus-core/",
                "packages/babilus-jobs/",
                "packages/babilus-runtime/",
            )
        ) or path in ("Cargo.toml", "Cargo.lock", "DEPENDENCIES.md"):
            gateway = native = True
        elif path.startswith(("config/", "capabilities/", "examples/", "tests/")):
            gateway = True
            if path.startswith("config/models/"):
                roles.add("training")
            # The console image contains these examples.
            if path.startswith("capabilities/publishing/proofread/eval/"):
                console = True
                roles.add("console")
        elif path.startswith("packages/babilus-shared/") or path in (
            "uv.lock",
            "pyproject.toml",
            "tools/pyproject.toml",
            "tools/dev/sync-python.py",
            "tools/lib/python-runtime.sh",
        ):
            gateway = True
            roles.update(python_roles)
        elif path.startswith(("tools/diagnostics/", "tools/models/", "tools/dev/")):
            gateway = True
        else:
            # CI, shared recipes, Compose or an unknown input can affect every role.
            full = True

    if full:
        roles = all_roles
        gateway = native = console = True
    if mode == "pr":
        # Both Rust targets are built and checked by native runners on PRs.
        roles.difference_update({"gateway", "job-consumer"})
    images = mode != "push"
    selected = [item for item in tests if item["name"] in roles]
    targets = [item for item in builds if images and item["name"] in roles]
    return {
        "code": bool(code) or full,
        "gateway": gateway,
        "console": console,
        "rust_images": native and mode == "pr",
        "tests": {"include": selected} if selected else None,
        "builds": {"include": targets} if targets else None,
    }


def main() -> None:
    from tools.ci.native_images import groups

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("push", "pr", "release"))
    parser.add_argument("--base", default="")
    parser.add_argument("--reuse", default="{}")
    args = parser.parse_args()
    paths = None if args.mode == "release" else changed_paths(args.base)
    result = plan(paths, args.mode)
    builds = result.pop("builds")
    reuse = json.loads(args.reuse)
    recipes = builds["include"] if isinstance(builds, dict) else []
    roles = {b["name"] for b in recipes}
    if (
        not isinstance(reuse, dict)
        or not set(reuse).issubset(roles)
        or (reuse and args.mode != "release")
    ):
        raise ValueError("Invalid reuse plan")
    fresh = [b for b in recipes if b["name"] not in reuse]
    result["native"] = groups(fresh)
    result["fresh"] = " ".join(b["name"] for b in fresh)
    for key, value in result.items():
        encoded = (
            value
            if isinstance(value, str)
            else json.dumps(value)
            if value is not None
            else ""
        )
        print(f"{key}={encoded}")


if __name__ == "__main__":
    main()
