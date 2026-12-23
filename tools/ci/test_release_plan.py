"""Release selection and native build checks with no registry or daemon."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.ci import release_plan as plan
from tools.ci.native_images import bake, groups
from tools.ci.native_images import main as build_native
from tools.ci.python_images import ROOT, matrices
from tools.lib.release import ROLES, RUST, manifest


class PlanTests(unittest.TestCase):
    def test_impacted_roles(self) -> None:
        all_roles = set(ROLES)
        workers = all_roles - {
            *RUST,
            "ops-console",
            "console",
            "training",
            "valkey",
            "postgres",
        }
        for path, expected in [
            ("apps/gateway/src/main.rs", set(RUST)),
            ("database/migrations/015.sql", set(RUST)),
            ("DEPENDENCIES.md", set(RUST)),
            ("LICENSE", all_roles),
            ("packages/babilus-runtime/THIRD_PARTY.md", set(RUST)),
            ("workers/face/src/api.py", {"face"}),
            ("workers/worker-images.yaml", workers),
            ("workers/face/pyproject.toml", workers | {"training"}),
            ("uv.lock", workers | {"training"}),
            ("packages/babilus-shared/src/api.py", workers | {"training"}),
            ("apps/training/README.md", {"training"}),
            ("config/models/defaults.yaml", {"training"}),
            ("deploy/images/valkey/Dockerfile", {"valkey"}),
            ("apps/console/src/App.tsx", {"console"}),
            ("bun.lock", {"console"}),
            ("docs/guide.md", set()),
            (".dockerignore", all_roles),
            ("unknown", all_roles),
        ]:
            with self.subTest(path=path):
                self.assertEqual(plan.affected([path]), expected)

    def test_previous_requires_ancestor_with_matching_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for role in ROLES:
                (folder / f"{role}.digest").write_text("sha256:" + "b" * 64)
            sha = "a" * 40

            def command(
                args: list[str], **kwargs: object
            ) -> subprocess.CompletedProcess[str]:
                if args[0] == "gh":
                    (Path(args[-1]) / "release.env").write_text(manifest(sha, folder))
                return subprocess.CompletedProcess(args, 0)

            with (
                patch.object(plan, "runs", return_value=[{"id": 1, "head_sha": sha}]),
                patch.object(
                    plan, "changed_paths", return_value=["workers/llm/src/app.py"]
                ),
                patch.object(subprocess, "run", side_effect=command) as run,
            ):
                self.assertEqual(set(plan.previous()), set(ROLES) - {"llm"})
                run.side_effect = None
                run.return_value.returncode = 1
                self.assertEqual(plan.previous(), {})

    def test_test_reuse_requires_successful_push_and_executed_job(self) -> None:
        sha = "a" * 40
        repo = "org/repository"
        run = {
            "id": 123,
            "head_sha": sha,
            "head_repository": {"full_name": repo},
            "event": "push",
            "status": "completed",
            "conclusion": "success",
            "path": ".github/workflows/ci.yml",
            "head_branch": "main",
        }
        job = {"name": "control-plane", "head_sha": sha, "conclusion": "success"}
        with patch.dict(os.environ, GITHUB_REPOSITORY=repo):
            cases: list[tuple[dict[str, object], dict[str, str]]] = [
                ({}, {}),
                ({"event": "pull_request"}, {}),
                ({"head_branch": "other"}, {}),
                ({"head_repository": {"full_name": "fork/repo"}}, {}),
                ({"conclusion": "failure"}, {}),
                ({"head_sha": "b" * 40}, {}),
                ({}, {"head_sha": "b" * 40}),
                ({}, {"conclusion": "skipped"}),
                ({}, {"name": "lint-test"}),
            ]
            for changes, job_changes in cases:
                with (
                    self.subTest(changes=changes, job=job_changes),
                    patch.object(
                        subprocess,
                        "check_output",
                        side_effect=[
                            json.dumps({"workflow_runs": [run | changes]}),
                            json.dumps({"jobs": [job | job_changes]}),
                        ],
                    ),
                ):
                    self.assertEqual(plan.tested(sha), not changes and not job_changes)

    def test_bake_write_access_is_limited_to_native_exports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for machine, arch in [("aarch64", "arm64"), ("x86_64", "amd64")]:
                env = {
                    "ARCH": arch,
                    "RUNNER_TEMP": tmp,
                    "GITHUB_SERVER_URL": "https://github.com",
                    "GITHUB_REPOSITORY": "Pirimera/babilus",
                    "GITHUB_SHA": "a" * 40,
                    "RECIPES": json.dumps(matrices(ROOT / "workers")[1]),
                    "GATEWAY": "gateway:test",
                    "CONSUMER": "consumer:test",
                }
                for smoke in (True, False):
                    flags = ["--rust-smoke"] if smoke else []
                    with (
                        self.subTest(arch=arch, smoke=smoke),
                        patch.dict(os.environ, env),
                        patch("platform.machine", return_value=machine),
                        patch("sys.argv", ["native_images", *flags]),
                        patch("subprocess.run") as run,
                    ):
                        build_native()
                        run.assert_called_once()
                        dest = Path(tmp) / "native" / arch
                        access = [] if smoke else [f"--allow=fs.write={dest}"]
                        self.assertEqual(
                            run.call_args.args[0],
                            ["docker", "buildx", "bake", *access, "--file", "-"],
                        )
                        targets = json.loads(run.call_args.kwargs["input"])["target"]
                        for role, target in targets.items():
                            expected = (
                                "type=docker"
                                if smoke
                                else f"type=oci,tar=false,dest={dest}/{role}"
                            )
                            self.assertEqual(target["output"], [expected])

    def test_native_groups_share_the_rust_builder_and_cover_each_platform(self) -> None:
        self.assertIsNone(groups([]))
        matrix = groups(matrices(ROOT / "workers")[1])
        assert matrix
        for arch, runner in [("amd64", "ubuntu-24.04"), ("arm64", "ubuntu-24.04-arm")]:
            names = []
            for row in matrix["include"]:
                if row["arch"] != arch:
                    continue
                self.assertEqual(row["runner"], runner)
                spec = bake(
                    json.loads(row["recipes"]), arch, Path("out"), "repo", "sha"
                )
                targets = spec["target"]
                assert isinstance(targets, dict)
                if set(targets).intersection(RUST):
                    self.assertEqual(set(targets), set(RUST))
                for name, entry in targets.items():
                    names.append(name)
                    self.assertEqual(entry["platforms"], ["linux/" + arch])
                    self.assertEqual(entry["no-cache"], name not in RUST)
                    self.assertEqual(entry.get("target"), RUST.get(name))
            self.assertCountEqual(names, ROLES)
