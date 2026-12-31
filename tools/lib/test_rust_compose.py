"""Resolve the production control plane with synthetic inputs and no access to a Docker engine."""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tools.lib import release

BASE = ("prod", "inference", "gpu")
Services = dict[str, dict[str, Any]]


def manifest() -> dict[str, str]:
    lines = ["SOURCE_COMMIT=" + "a" * 40]
    for role in release.ROLES:
        digest = hashlib.sha256(role.encode()).hexdigest()
        image = f"{release.repository(role)}@sha256:{digest}"
        lines.append(f"{release.variable(role)}={image}")
    return release.parse_manifest("\n".join(lines))


class RustComposeTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "deploy/compose").mkdir(parents=True)
        for name in (*BASE, "control", "web-console"):
            file = Path("deploy/compose") / f"{name}.yaml"
            shutil.copyfile(release.ROOT / file, self.root / file)
        (self.root / ".job-keys.env").touch()
        self.env = self.root / ".env"
        self.env.write_text(
            "POSTGRES_PASSWORD=isolated-db-password\n"
            "PLATFORM_ADMIN_KEY=isolated-admin-key\n"
            "DEVICE_PROFILE=dgx-spark-gb10\n"
            "OPS_REQUIRE_TAILSCALE=true\n"
        )

    def render(self, pins: dict[str, str]) -> str:
        command = [
            "docker",
            "compose",
            "--project-name",
            "rehearsal",
            "--env-file",
            ".env",
        ]
        for name in BASE:
            command.extend(["-f", f"deploy/compose/{name}.yaml"])
        command.extend(
            [
                "--profile",
                "core",
                "--profile",
                "inference",
                "config",
                "--format",
                "json",
            ]
        )
        return subprocess.run(
            command,
            check=True,
            cwd=self.root,
            env={
                "PATH": os.environ["PATH"],
                "HOME": str(self.root),
                "DOCKER_HOST": f"unix://{self.root}/offline.sock",
                **pins,
            },
            capture_output=True,
            text=True,
            timeout=20,
        ).stdout

    def services(self, pins: dict[str, str]) -> Services:
        raw = self.render(pins)
        release.verify_config(raw, pins, native=False)
        services: Services = json.loads(raw)["services"]
        return services

    def test_default_services_use_hardened_rust_binaries(self) -> None:
        services = self.services(manifest())
        for role, binary in release.RUST.items():
            service = services[role]
            self.assertEqual(
                service["entrypoint"], [f"/usr/local/bin/babilus-{binary}"]
            )
            self.assertFalse(service.get("command"))
            self.assertTrue(service["read_only"])
            self.assertEqual(service["cap_drop"], ["ALL"])
            self.assertIn("no-new-privileges:true", service["security_opt"])
            self.assertEqual(
                service["healthcheck"]["test"],
                ["CMD", "/usr/local/bin/babilus-health", binary],
            )
            self.assertEqual(service["environment"]["BABILUS_RUNTIME"], "service")

    def test_rejects_command_and_image_drift(self) -> None:
        pins = manifest()
        for role in release.RUST:
            for change in (
                {"entrypoint": ["python"]},
                {"command": ["-m", "src.jobs.worker"]},
                {"image": "stale"},
            ):
                document = json.loads(self.render(pins))
                document["services"][role].update(change)
                with (
                    self.subTest(role=role, change=change),
                    self.assertRaises(release.ReleaseError),
                ):
                    release.verify_config(json.dumps(document), pins, native=False)

    def test_device_profile_is_required(self) -> None:
        self.env.write_text(
            self.env.read_text().replace("DEVICE_PROFILE=dgx-spark-gb10\n", "")
        )
        with self.assertRaises(subprocess.CalledProcessError) as error:
            self.render(manifest())
        self.assertIn("DEVICE_PROFILE", error.exception.stderr)

    def test_mock_flags_reach_the_service_and_fail_gb10_validation(self) -> None:
        pins = manifest()
        original = self.env.read_text()
        for flag in ("LLM_MOCK", "VLM_MOCK"):
            self.env.write_text(original + f"{flag}=true\n")
            raw = self.render(pins)
            services = json.loads(raw)["services"]
            for role in ("gateway", "job-consumer"):
                self.assertEqual(services[role]["environment"][flag], "true")
            with self.assertRaises(release.ReleaseError):
                release.verify_config(raw, pins, native=False)
