"""Prove through the GitHub API that the control-plane checks passed on this Git tree.

Only a push to main or a Release may use the answer. Every fact comes from GitHub
or from the trusted checkout. Names, artifacts, logs and outputs of a pull request
are never evidence. Any doubt means that the checks run again.
"""

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

WORKFLOW = ".github/workflows/ci.yml"
# GitHub records the merge commit that supplied this local reusable workflow.
REFERENCED = ".github/workflows/rust-images.yml"
SHA = re.compile("[0-9a-f]{40}")


def api(path: str) -> Any:
    return json.loads(subprocess.check_output(["gh", "api", path], timeout=60))


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True, timeout=60).strip()


def successful_runs(repo: str, event: str, sha: str) -> list[dict[str, Any]]:
    url = (
        f"repos/{repo}/actions/workflows/ci.yml/runs"
        f"?status=success&event={event}&head_sha={sha}&per_page=20"
    )
    return [
        run
        for run in api(url)["workflow_runs"]
        if run["path"] == WORKFLOW
        and run["event"] == event
        and run["head_sha"] == sha
        and run["repository"]["full_name"] == repo
        # A fork never supplies evidence, even after its pull request is merged.
        and run["head_repository"]["full_name"] == repo
        and run["status"] == "completed"
        and run["conclusion"] == "success"
    ]


def control_passed(repo: str, run: dict[str, Any]) -> bool:
    """A green run may have skipped the regression, so require the executed job."""
    jobs = api(f"repos/{repo}/actions/runs/{run['id']}/jobs?per_page=100")["jobs"]
    matches = [job for job in jobs if job["name"] == "control-plane"]
    return (
        len(matches) == 1
        and matches[0]["run_id"] == run["id"]
        and matches[0]["head_sha"] == run["head_sha"]
        and matches[0]["status"] == "completed"
        and matches[0]["conclusion"] == "success"
    )


def tested_merge(repo: str, run: dict[str, Any], number: int, tree: str) -> bool:
    """Check that a pull request run used a GitHub merge commit with this tree."""
    references = run["referenced_workflows"]
    if len(references) != 1:
        return False
    sha = references[0]["sha"]
    if (
        not SHA.fullmatch(sha)
        or references[0]["ref"] != f"refs/pull/{number}/merge"
        or references[0]["path"] != f"{repo}/{REFERENCED}@{sha}"
    ):
        return False
    commit = api(f"repos/{repo}/git/commits/{sha}")
    parents = [parent["sha"] for parent in commit["parents"]]
    if (
        commit["sha"] != sha
        or commit["tree"]["sha"] != tree
        # GitHub signs the merge commits it creates. Contributors cannot.
        or commit["verification"]["verified"] is not True
        or commit["committer"]["email"] != "noreply@github.com"
        or len(parents) != 2
        or parents[1] != run["head_sha"]
        or not SHA.fullmatch(parents[0])
    ):
        return False
    # The other parent must be a commit that main already contained.
    return (
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", parents[0], "HEAD"],
            check=False,
            stderr=subprocess.DEVNULL,
            timeout=60,
        ).returncode
        == 0
    )


def pull_request_tested(repo: str, sha: str) -> bool:
    tree = api(f"repos/{repo}/git/commits/{sha}")["tree"]["sha"]
    if (
        not SHA.fullmatch(tree)
        or git("rev-parse", "HEAD") != sha
        or git("rev-parse", "HEAD^{tree}") != tree
    ):
        return False
    pulls = api(
        f"repos/{repo}/pulls?state=closed&base=main&sort=updated&direction=desc&per_page=30"
    )
    for pull in pulls:
        if (
            pull["merge_commit_sha"] != sha
            or not pull["merged_at"]
            or pull["base"]["ref"] != "main"
            or pull["base"]["repo"]["full_name"] != repo
            # The repository of a deleted fork is null.
            or (pull["head"]["repo"] or {}).get("full_name") != repo
        ):
            continue
        for run in successful_runs(repo, "pull_request", pull["head"]["sha"]):
            if tested_merge(repo, run, pull["number"], tree) and control_passed(
                repo, run
            ):
                print(f"Control plane passed on tree {tree} in run {run['id']}")
                return True
    return False


def tested(sha: str) -> bool:
    repo = os.environ["GITHUB_REPOSITORY"]
    try:
        if not SHA.fullmatch(sha):
            return False
        for run in successful_runs(repo, "push", sha):
            if run["head_branch"] == "main" and control_passed(repo, run):
                print(f"Control plane passed on commit {sha} in run {run['id']}")
                return True
        return pull_request_tested(repo, sha)
    except (
        subprocess.SubprocessError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
    ) as error:
        print(
            f"::warning::No usable control-plane evidence ({type(error).__name__}). "
            "Running the checks."
        )
        return False


def main() -> None:
    control = tested(os.environ["GITHUB_SHA"])
    if not control:
        print("The control-plane checks run on this commit.")
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as out:
        print("control=" + json.dumps(control), file=out)


if __name__ == "__main__":
    main()
