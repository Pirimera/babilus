"""Reject every control-plane result that GitHub does not prove for this exact tree."""

import copy
import os
import subprocess
import unittest
from typing import Any
from unittest.mock import patch

from tools.ci import tested_tree

REPO = "org/repository"
MAIN, HEAD, MERGE, BASE, TREE, OTHER = (c * 40 for c in "abcdef")
RUST = f"{REPO}/.github/workflows/rust-images.yml@"


def run(event: str, sha: str, number: int) -> dict[str, Any]:
    return {
        "id": number,
        "path": ".github/workflows/ci.yml",
        "event": event,
        "head_sha": sha,
        "head_branch": "main" if event == "push" else "topic",
        "repository": {"full_name": REPO},
        "head_repository": {"full_name": REPO},
        "status": "completed",
        "conclusion": "success",
        "referenced_workflows": [
            {"path": RUST + MERGE, "sha": MERGE, "ref": "refs/pull/7/merge"}
        ],
    }


def job(run_id: int, sha: str) -> dict[str, Any]:
    return {
        "name": "control-plane",
        "run_id": run_id,
        "head_sha": sha,
        "status": "completed",
        "conclusion": "success",
    }


class Github:
    """The relevant API state after a squash merge of an up-to-date branch."""

    def __init__(self) -> None:
        self.push: list[Any] = []
        self.requests = [run("pull_request", HEAD, 2)]
        self.jobs = {1: [job(1, MAIN)], 2: [job(2, HEAD)]}
        self.main: dict[str, Any] = {"sha": MAIN, "tree": {"sha": TREE}}
        self.merge: dict[str, Any] = {
            "sha": MERGE,
            "tree": {"sha": TREE},
            "parents": [{"sha": BASE}, {"sha": HEAD}],
            "verification": {"verified": True},
            "committer": {"email": "noreply@github.com"},
        }
        self.pull: dict[str, Any] = {
            "number": 7,
            "merge_commit_sha": MAIN,
            "merged_at": "2026-12-24T21:01:32Z",
            "base": {"ref": "main", "repo": {"full_name": REPO}},
            "head": {"sha": HEAD, "repo": {"full_name": REPO}},
        }
        self.local = {"HEAD": MAIN, "HEAD^{tree}": TREE}
        self.ancestor = 0

    def api(self, path: str) -> Any:
        if "/workflows/ci.yml/runs" in path:
            return {
                "workflow_runs": self.push if "event=push" in path else self.requests
            }
        if "/jobs" in path:
            return {"jobs": self.jobs[int(path.split("/")[5])]}
        if "/git/commits/" in path:
            return self.main if path.endswith(MAIN) else self.merge
        assert "/pulls?" in path, path
        return [self.pull]

    def tested(self) -> bool:
        done: subprocess.CompletedProcess[str] = subprocess.CompletedProcess(
            [], self.ancestor
        )
        with (
            patch.dict(os.environ, GITHUB_REPOSITORY=REPO),
            patch.object(tested_tree, "api", self.api),
            patch.object(tested_tree, "git", lambda *args: self.local[args[-1]]),
            patch.object(subprocess, "run", return_value=done),
        ):
            return tested_tree.tested(MAIN)


def change(target: Any, path: str, value: object) -> None:
    *keys, last = [int(k) if k.isdigit() else k for k in path.split(".")]
    for key in keys:
        target = target[key]
    target[last] = value


class EvidenceTests(unittest.TestCase):
    def test_pull_request_on_the_same_tree(self) -> None:
        self.assertTrue(Github().tested())

    def test_push_requires_success_on_main_and_an_executed_job(self) -> None:
        for path, value in (
            (None, None),
            ("event", "pull_request"),
            ("head_branch", "other"),
            ("head_repository.full_name", "fork/repository"),
            ("path", ".github/workflows/other.yml"),
            ("status", "in_progress"),
            ("conclusion", "failure"),
            ("head_sha", OTHER),
        ):
            with self.subTest(path=path):
                github = Github()
                github.requests = []
                github.push = [run("push", MAIN, 1)]
                if path:
                    change(github.push[0], path, value)
                self.assertEqual(github.tested(), path is None)
        for key, wrong in (
            ("conclusion", "skipped"),
            ("name", "lint-test"),
            ("head_sha", OTHER),
            ("run_id", 9),
        ):
            with self.subTest(job=key):
                github = Github()
                github.requests = []
                github.push = [run("push", MAIN, 1)]
                github.jobs[1][0][key] = wrong
                self.assertFalse(github.tested())

    def test_skipped_push_falls_back_to_the_pull_request(self) -> None:
        github = Github()
        github.push = [run("push", MAIN, 1)]
        github.jobs[1][0]["conclusion"] = "skipped"
        self.assertTrue(github.tested())

    def test_every_pull_request_fact_is_required(self) -> None:
        for part, path, value in (
            ("main", "tree.sha", OTHER),
            ("local", "HEAD", OTHER),
            ("local", "HEAD^{tree}", OTHER),
            ("pull", "merge_commit_sha", OTHER),
            ("pull", "merged_at", None),
            ("pull", "base.ref", "other"),
            ("pull", "base.repo.full_name", "fork/repository"),
            ("pull", "head.repo.full_name", "fork/repository"),
            ("pull", "head.repo", None),
            ("pull", "head.sha", OTHER),
            ("pull", "number", 8),
            ("requests", "0.event", "push"),
            ("requests", "0.path", ".github/workflows/fake.yml"),
            ("requests", "0.head_sha", OTHER),
            ("requests", "0.head_repository.full_name", "fork/repository"),
            ("requests", "0.conclusion", "failure"),
            ("requests", "0.status", "in_progress"),
            ("requests", "0.referenced_workflows", []),
            ("requests", "0.referenced_workflows.0.ref", "refs/heads/main"),
            ("requests", "0.referenced_workflows.0.path", RUST + "main"),
            ("requests", "0.referenced_workflows.0.sha", "main"),
            ("merge", "sha", OTHER),
            ("merge", "tree.sha", OTHER),
            ("merge", "verification.verified", False),
            ("merge", "committer.email", "user@example.com"),
            ("merge", "parents.1.sha", OTHER),
            ("merge", "parents", [{"sha": HEAD}]),
            ("jobs", "2", []),
        ):
            with self.subTest(part=part, path=path):
                github = Github()
                change(getattr(github, part), path, value)
                self.assertFalse(github.tested())

    def test_ambiguous_or_unrelated_history_is_rejected(self) -> None:
        github = Github()
        github.ancestor = 1
        self.assertFalse(github.tested())
        github = Github()
        github.jobs[2].append(copy.deepcopy(github.jobs[2][0]))
        self.assertFalse(github.tested())
        github = Github()
        github.requests[0]["referenced_workflows"] *= 2
        self.assertFalse(github.tested())

    def test_missing_answers_run_the_checks(self) -> None:
        for error in (
            subprocess.CalledProcessError(1, "gh"),
            subprocess.TimeoutExpired("gh", 60),
            FileNotFoundError("gh"),
            ValueError("not JSON"),
            KeyError("workflow_runs"),
        ):
            with (
                self.subTest(error=type(error).__name__),
                patch.dict(os.environ, GITHUB_REPOSITORY=REPO),
                patch.object(tested_tree, "api", side_effect=error),
            ):
                self.assertFalse(tested_tree.tested(MAIN))


if __name__ == "__main__":
    unittest.main()
