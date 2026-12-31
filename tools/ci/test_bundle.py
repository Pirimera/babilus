"""Exercise the installed CLI layout without an engine or a live host."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.lib import deployment
from tools.lib.release import ROLES, repository, variable

ROOT = Path(__file__).resolve().parents[2]


class RuntimeBundleTests(unittest.TestCase):
    def test_installed_commands_resolve_from_outside_the_checkout(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "runtime"
            install = [
                "bash",
                "-ec",
                (
                    'source "$1/tools/lib/install-runtime-bundle.sh"\n'
                    'babilus_verify_runtime_bundle_manifest "$1"\n'
                    'babilus_install_runtime_bundle "$2" "$1"'
                ),
                "bash",
                str(ROOT),
                str(target),
            ]
            extra = target / "deploy/compose/custom.yaml"
            extra.parent.mkdir(parents=True)
            extra.write_text("services: {}")
            for _ in range(2):
                subprocess.run(install, cwd=directory, check=True, capture_output=True)
            self.assertFalse((target / "deploy/docker-compose.custom.yml").exists())
            for old in (
                "production-stack-up.sh",
                "weekly-train.sh",
                "init-job-keys.py",
            ):
                alias = target / "scripts" / old
                self.assertTrue(alias.is_symlink())
                self.assertTrue(alias.resolve(strict=True).is_relative_to(target))
            result = subprocess.run(
                [str(target / "scripts/production-stack-up.sh"), "--help"],
                cwd=directory,
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertIn("verify", result.stdout)
            self.assertFalse((target / "tools/ci").exists())
            inventory = subprocess.check_output(
                [
                    sys.executable,
                    "-I",
                    str(target / "tools/diagnostics/release_inventory.py"),
                ],
                cwd=directory,
                text=True,
            )
            report = json.loads(inventory)
            self.assertEqual(report["plan"], "repository_defaults")
            self.assertIsNone(report["observed_at"])
            self.assertGreater(report["schema"]["expected_version"], 0)

            # Installed profiles use the site's catalog, copied by bootstrap.
            shutil.copytree(ROOT / "config/devices", target / "config/devices")
            launcher = target / "scripts/production-stack-up.sh"
            profile = target / "deploy/profiles/cpu-cloud.json"
            command = [str(launcher), "plan", "--profile", str(profile)]
            env = {
                "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}",
                "HOME": directory,
                "DOCKER_HOST": f"unix://{target}/offline.sock",
            }
            preview = json.loads(
                subprocess.check_output(command, cwd=directory, env=env)
            )
            self.assertEqual(preview["support"], "release")
            self.assertEqual(len(preview["services"]), 4)
            self.assertTrue(
                all(image is None for image in preview["services"].values())
            )
            self.assertEqual(preview["ports"], {"gateway": "127.0.0.1:3080:3080"})
            self.assertEqual(preview["gpu_reservations"], {})
            self.assertNotIn("ollama-show", preview["checks"])
            (target / ".release-source").write_text("a" * 40)
            (target / "release.env").write_text(
                "SOURCE_COMMIT="
                + "a" * 40
                + "\n"
                + "".join(
                    f"{variable(role)}={repository(role)}@sha256:{'a' * 64}\n"
                    for role in preview["services"]
                )
            )
            (target / ".env").write_text(
                "DEVICE_PROFILE=vps-cpu\nPOSTGRES_PASSWORD=isolated-password\nPLATFORM_ADMIN_KEY=isolated-key\n"
            )
            (target / ".job-keys.env").touch()
            pinned = subprocess.check_output(command, cwd=directory, env=env)
            self.assertNotIn(b"isolated-", pinned)
            self.assertTrue(all(json.loads(pinned)["services"].values()))
            command[1] = "check"
            self.assertIn(
                b"Validated 4 services",
                subprocess.check_output(command, cwd=directory, env=env),
            )
            command[1] = "up"
            remote = target / "deploy/profiles/cpu-remote.json"
            command[-1] = str(remote)
            # Reach registration validation on either supported CPU architecture.
            settings = json.loads(remote.read_text())
            settings.pop("web_console_port", None)
            settings.update(platform=deployment.host_platform(), console_port=None)
            remote.write_text(json.dumps(settings))
            blocked = subprocess.run(
                command, cwd=directory, env=env, capture_output=True, check=False
            )
            self.assertNotEqual(blocked.returncode, 0)
            self.assertIn(b"Invalid private model registration", blocked.stderr)
            self.assertNotIn(b"isolated-", blocked.stderr)

            (target / ".env").write_text(
                "DEVICE_PROFILE=dgx-spark-gb10\nPOSTGRES_PASSWORD=local-test-123456\nPLATFORM_ADMIN_KEY=isolated-test\n"
            )
            (target / ".job-keys.env").touch()

            def render(*files: str) -> dict[str, object]:
                raw = subprocess.check_output(
                    [
                        "docker",
                        "compose",
                        "--env-file",
                        ".env",
                        *(part for file in files for part in ("-f", file)),
                        "--profile",
                        "core",
                        "--profile",
                        "inference",
                        "config",
                        "--format",
                        "json",
                    ],
                    cwd=target,
                    env={
                        "PATH": os.environ["PATH"],
                        "HOME": directory,
                        "DEVICE_PROFILE": "dgx-spark-gb10",
                        **{
                            variable(role): f"{repository(role)}@sha256:" + "a" * 64
                            for role in ROLES
                        },
                    },
                    stderr=subprocess.PIPE,
                )
                document: dict[str, object] = json.loads(raw)
                return document

            modern = render("deploy/compose/base.yaml")
            self.assertEqual(modern["name"], "deploy")
            self.assertEqual(modern, render("deploy/docker-compose.yml"))
            self.assertIn(str(target / "database/schema/init.sql"), json.dumps(modern))
            for name in ("postgres", "valkey"):
                context = target / "deploy/images" / name
                self.assertTrue((context / "Dockerfile").is_file())
                self.assertIn(str(context), json.dumps(modern))

            layers = ("prod", "inference", "gpu")
            installed = render(*(f"deploy/compose/{name}.yaml" for name in layers))
            legacy = render(*(f"deploy/docker-compose.{name}.yml" for name in layers))
            self.assertEqual(installed, legacy)
            self.assertEqual(installed["name"], "deploy")
