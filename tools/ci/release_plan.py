"""Select previously verified inputs on a trusted Release checkout only."""

import argparse
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from tools.ci.scope import changed_paths
from tools.lib.release import ROLES, RUST, parse_manifest, variable


def affected(paths: list[str]) -> set[str]:
    """Invalidate both Rust targets together. Unclassified inputs invalidate everything."""
    roles = set(ROLES)
    workers = roles - {
        *RUST,
        "postgres",
        "valkey",
        "ops-console",
        "console",
        "training",
    }
    changed: set[str] = set()
    for path in paths:
        if path.startswith(("docs/", ".agents/", "tests/")) or path in {
            "README.md",
            "AGENTS.md",
        }:
            continue
        if path.startswith(
            (
                "apps/gateway/",
                "apps/job-consumer/",
                "packages/babilus-runtime/",
                "packages/babilus-jobs/",
                "packages/babilus-core/",
                "database/",
                "contracts/",
            )
        ) or path in {"Cargo.toml", "Cargo.lock", "DEPENDENCIES.md"}:
            changed.update(RUST)
        elif path.startswith("apps/ops-console/"):
            changed.add("ops-console")
        elif path.startswith(("apps/console/", "packages/publikit/")) or path in {
            "package.json",
            "bun.lock",
            "bunfig.toml",
        }:
            changed.add("console")
        elif path.startswith(("deploy/images/postgres/", "deploy/images/valkey/")):
            changed.add(path.split("/")[2])
        elif (
            path.startswith(
                (
                    "packages/babilus-shared/",
                    "tools/lib/python-runtime.sh",
                    "tools/dev/sync-python.py",
                )
            )
            or path
            in {
                "pyproject.toml",
                "uv.lock",
                "tools/pyproject.toml",
                "apps/training/pyproject.toml",
            }
            or (path.startswith("workers/") and path.endswith("/pyproject.toml"))
        ):
            changed.update(workers | {"training"})
        elif path.startswith("workers/"):
            worker = path.split("/")[1]
            changed.update({worker} if worker in workers else workers)
        elif path.startswith(("apps/training/", "config/models/")):
            changed.add("training")
        elif path.startswith("tools/ci/test_") and path.endswith(".py"):
            continue
        else:
            return roles
    return changed


def runs(workflow: str, sha: str = "") -> list[dict[str, Any]]:
    repo = os.environ["GITHUB_REPOSITORY"]
    url = (
        f"repos/{repo}/actions/workflows/{workflow}.yml/runs?status=success&per_page=20"
    )
    if sha:
        url += f"&branch=main&event=push&head_sha={sha}"
    result = json.loads(subprocess.check_output(["gh", "api", url]))
    return [
        r
        for r in result["workflow_runs"]
        if r["path"] == f".github/workflows/{workflow}.yml"
        and r["head_repository"]["full_name"] == repo
        and (
            (workflow == "ci" and r["event"] == "push" and r["head_branch"] == "main")
            or (
                workflow == "release"
                and (
                    (r["event"] == "workflow_dispatch" and r["head_branch"] == "main")
                    or (
                        r["event"] == "push"
                        and re.fullmatch(
                            r"v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?",
                            r["head_branch"],
                        )
                    )
                )
            )
        )
        and r["status"] == "completed"
        and r["conclusion"] == "success"
        and (not sha or r["head_sha"] == sha)
    ]


def tested(sha: str) -> bool:
    # A green scoped push may have skipped the expensive database regression.
    matches = runs("ci", sha)
    if not matches:
        return False
    repo = os.environ["GITHUB_REPOSITORY"]
    url = f"repos/{repo}/actions/runs/{matches[0]['id']}/jobs?per_page=100"
    jobs = json.loads(subprocess.check_output(["gh", "api", url]))["jobs"]
    return any(
        job["name"] == "control-plane"
        and job["head_sha"] == sha
        and job["conclusion"] == "success"
        for job in jobs
    )


def previous() -> dict[str, str]:
    for run in runs("release"):
        sha = run["head_sha"]
        if (
            not re.fullmatch("[0-9a-f]{40}", sha)
            or subprocess.run(
                ["git", "merge-base", "--is-ancestor", sha, "HEAD"], check=False
            ).returncode
        ):
            continue
        paths = changed_paths(sha)
        if paths is None:
            return {}
        changed = affected(paths)
        if changed == set(ROLES):
            return {}
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(
                [
                    "gh",
                    "run",
                    "download",
                    str(run["id"]),
                    "-n",
                    f"release-{sha}",
                    "-D",
                    tmp,
                ],
                check=True,
            )
            pins = parse_manifest((Path(tmp) / "release.env").read_text())
            if pins["SOURCE_COMMIT"] != sha:
                raise ValueError("Mismatched previous manifest")
            print(
                f"Reusing unchanged roles from successful Release {run['id']} at {sha}"
            )
            return {role: pins[variable(role)] for role in ROLES if role not in changed}
    return {}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fresh", action="store_true")
    args = parser.parse_args()
    reuse: dict[str, str] = {}
    control = False
    if not args.fresh:
        try:
            control = tested(os.environ["GITHUB_SHA"])
            reuse = previous()
        except (
            subprocess.CalledProcessError,
            OSError,
            ValueError,
            KeyError,
            TypeError,
            RuntimeError,
        ):
            print(
                "::warning::Missing or invalid release evidence. Running full checks and builds."
            )
            control = False
    print("Images to rescan by digest:", sorted(reuse))
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as out:
        print("reuse=" + json.dumps(reuse, separators=(",", ":")), file=out)
        print("control=" + json.dumps(control), file=out)


if __name__ == "__main__":
    main()
