"""Signed package and real Compose config, with a disposable simulated engine."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from unittest.mock import patch

from deploy.install import portable
from tests.fixtures.remote import certificate
from tools.ci.test_portable import PortableFixture
from tools.diagnostics import release_inventory as inventory
from tools.lib import deployment, offline, release, rollout


class RolloutTests(PortableFixture):
    def setUp(self) -> None:
        super().setUp()
        self.fresh()
        self.old = (self.site / "current").resolve()
        catalog = self.src / "config/devices/profiles.yaml"
        with catalog.open("a") as file:
            file.write("# candidate\n")
        self.git("add", "config/devices/profiles.yaml")
        self.new = self.build("candidate")
        self.invoke(sys.executable, "-I", self.new, "stage", self.site)
        self.candidate = self.site / "releases" / self.revisions[self.new]
        self.backup = self.root / "backup"
        self.backup.write_bytes(b"private synthetic backup")
        self.backup.chmod(0o600)
        self.digest = hashlib.sha256(self.backup.read_bytes()).hexdigest()
        self.project = deployment.project_name(self.old)
        self.flag = "true"
        self.pending = "0"
        self.volume = self.project + "_postgres_data"
        self.history = inventory.migrations(self.old)
        self.journal = self.site / ".rollout.json"
        self.images: dict[str, str] = {}
        self.commands: list[tuple[str, ...]] = []
        self.fail_service = ""
        self.allow_stores = False
        self.valkey_volume = self.project + "_valkey_data"
        self.enterContext(patch.dict(os.environ, self.env, clear=True))
        self.configure("cpu-cloud")
        real = rollout.Stack.compose

        def compose(stack: rollout.Stack, *args: str) -> str:
            if args[0] == "config":
                result = real(stack, *args)
                services = json.loads(result)["services"]
                self.assertNotIn("ops-console", services)
                self.assertFalse(services.get("console", {}).get("environment"))
                return result
            self.commands.append(args)
            if args[0] == "up":
                self.assertIn("--no-deps", args)
                self.assertIn("never", args)
                for name in args[args.index("180") + 1 :]:
                    if not self.allow_stores:
                        self.assertNotIn(name, rollout.PROTECTED)
                    if self.fail_service == name:
                        raise subprocess.CalledProcessError(1, "fixture")
                    self.images[name] = str(stack.plan.images[name])
            elif args[0] == "stop":
                self.images.pop(args[-1], None)
            elif args[0] == "run":
                self.assertIn(args[-2], ("gateway", "job-consumer"))
                self.assertEqual(args[-1], "--check")
            elif args[0] == "exec":
                self.assertEqual(args[-1], "SAVE")
                return "OK"
            else:
                self.assertEqual(args[0], "pull")
                if not self.allow_stores:
                    self.assertFalse(set(args) & rollout.PROTECTED)
            return ""

        self.enterContext(patch.object(rollout.Stack, "compose", compose))
        self.enterContext(patch.object(inventory, "containers", self.containers))
        self.enterContext(patch.object(inventory, "docker", self.docker))

    def configure(self, name: str) -> None:
        # Exercise each plan without claiming a native GPU or actual image startup.
        profile = json.loads((self.old / f"deploy/profiles/{name}.json").read_bytes())
        # CPU package and launcher subprocesses check the actual host. Only
        # simulate the fixed GB10 architecture for in-process transitions.
        if name in deployment.CPU:
            profile["platform"] = deployment.host_platform()
        else:
            self.enterContext(
                patch.object(
                    deployment, "host_platform", return_value=profile["platform"]
                )
            )
        path = self.site / "deployment.json"
        path.write_text(json.dumps(profile))
        env = self.site / ".env"
        env.write_text(env.read_text().replace("vps-cpu", profile["device_profile"]))
        plan = rollout.Stack(self.old, deployment.read_profile(path)).plan
        self.images = {k: str(v) for k, v in plan.images.items()}

    def containers(self, project: str) -> dict[str, list[inventory.Instance]]:
        self.assertEqual(project, self.project)
        return {
            name: [inventory.Instance(name, "running", image, None)]
            for name, image in self.images.items()
        }

    def docker(self, *args: str) -> str:
        if args[:2] == ("image", "inspect"):
            return "\n".join(image.split("@")[1] for image in args[4:])
        if args[:2] == ("container", "inspect"):
            if args[-1] == "valkey":
                return self.valkey_volume
            return (
                self.volume if args[-1] == "postgres" else self.project + "_ollama_data"
            )
        if args[-1] == "platform:maintenance_mode":
            return self.flag
        if args[-1] == rollout.OUTSTANDING:
            return self.pending
        self.assertIn("schema_migrations", args[-1])
        return "\n".join(self.history)

    def perform(self, action: str) -> None:
        _, files = portable.read_package(self.new)
        args = argparse.Namespace(
            action=action,
            backup=self.backup,
            backup_sha256=self.digest,
            stores_rehearsed=self.allow_stores,
        )
        portable.transition(self.site, args, self.package, files)

    def phase(self) -> str:
        return str(json.loads(self.journal.read_bytes())["phase"])

    def accept(self) -> None:
        self.flag = "false"
        with patch.object(release, "deploy") as verify:
            self.perform("accept")
            self.assertEqual(verify.call_args.kwargs["mode"], "verify-running")
        self.assertEqual(self.phase(), "accepted")

    def test_cpu_accept_then_rollback_preserves_latest_settings(self) -> None:
        self.perform("activate")
        self.assertEqual((self.site / "current").resolve(), self.candidate)
        self.assertEqual(self.phase(), "awaiting_acceptance")
        self.assertIn(
            "pending rollout",
            self.invoke(
                self.candidate / "tools/release/production-stack-up.sh", "up", fail=True
            ),
        )
        self.assertEqual(
            [c[-1] for c in self.commands if c[0] == "up"], ["gateway", "job-consumer"]
        )
        with self.assertRaises(deployment.ReleaseError):
            self.perform("activate")
        with self.assertRaisesRegex(deployment.ReleaseError, "maintenance"):
            self.perform("accept")
        self.flag = "false"
        with (
            patch.object(
                release, "deploy", side_effect=deployment.ReleaseError("readiness")
            ),
            self.assertRaisesRegex(deployment.ReleaseError, "readiness"),
        ):
            self.perform("accept")
        self.assertEqual(self.phase(), "awaiting_acceptance")
        self.accept()
        policy = self.site / "config/tenants/tenant.yaml"
        policy.write_text("fixture-personal-data")
        keyring = (self.site / ".job-keys.env").read_bytes()
        self.flag = "true"
        self.perform("rollback")
        self.accept()
        self.assertEqual((self.site / "current").resolve(), self.old)
        self.assertEqual(policy.read_text(), "fixture-personal-data")
        self.assertEqual((self.site / ".job-keys.env").read_bytes(), keyring)
        self.assertNotIn("fixture-", self.journal.read_text())

    def test_offline_switch_checks_both_caches_and_recovers_without_pull(self) -> None:
        path = self.site / "deployment.json"
        profile = json.loads(path.read_bytes())
        profile["offline"] = True
        path.write_text(json.dumps(profile))
        with patch.object(offline, "cached") as cache:
            cache.side_effect = [None, deployment.ReleaseError("missing image")]
            with self.assertRaisesRegex(deployment.ReleaseError, "missing image"):
                self.perform("activate")
            self.assertFalse(self.commands)
            self.assertFalse(self.journal.exists())
            cache.side_effect = None
            self.perform("activate")
            self.accept()
            self.flag = "true"
            self.perform("rollback")
            self.accept()
            self.assertEqual((self.site / "current").resolve(), self.old)
            self.assertFalse(any(cmd[0] == "pull" for cmd in self.commands))
            self.assertEqual(cache.call_count, 5)

    def test_remote_verification_precedes_activation_and_rollback(self) -> None:
        with patch.dict(os.environ, {"PATH": os.defpath}):
            _, settings = certificate(self.root)
        with (self.site / ".env").open("a") as env:
            env.writelines(f"{k}={v}\n" for k, v in settings.items())
        key = self.site / ".console-keys.env"
        key.write_text(
            'CONSOLE_ORIGIN=http://127.0.0.1:3091\nCONSOLE_SECRET_KEYS={"v1":"synthetic"}\n'
        )
        key.chmod(0o600)
        self.configure("cpu-remote")
        with (
            patch("babilus_shared.remote.Remote.probe", side_effect=OSError),
            self.assertRaisesRegex(deployment.ReleaseError, "TLS or model"),
        ):
            self.perform("activate")
        self.assertFalse(self.commands)
        self.assertFalse(self.journal.exists())
        with patch("babilus_shared.remote.Remote.probe") as probe:
            self.perform("activate")
            self.perform("rollback")
            self.assertEqual(probe.call_count, 2)
        self.accept()
        self.assertEqual((self.site / "current").resolve(), self.old)
        self.assertNotIn("synthetic-remote-token", self.journal.read_text())

    def test_store_change_requires_rehearsal_and_preserves_volumes(self) -> None:
        before = self.images.copy()
        with (self.src / "config/devices/profiles.yaml").open("a") as file:
            file.write("# next\n")
        with patch.dict(os.environ, {"PATH": os.defpath}):
            self.git("add", "config/devices/profiles.yaml")
            self.new = self.build("stores", stores=True)
        self.invoke(sys.executable, "-I", self.new, "stage", self.site)
        with self.assertRaisesRegex(deployment.ReleaseError, "rehearsed"):
            self.perform("activate")
        self.assertFalse(self.commands)
        self.allow_stores = True
        self.perform("activate")
        self.assertNotEqual(before["postgres"], self.images["postgres"])
        self.assertEqual(sum(c[-1] == "SAVE" for c in self.commands), 1)
        with (
            patch.object(self, "valkey_volume", "unrelated"),
            self.assertRaisesRegex(deployment.ReleaseError, "Unexpected valkey volume"),
        ):
            self.perform("rollback")
        self.perform("rollback")
        self.assertEqual(self.images, before)
        self.accept()

    def test_gb10_partial_failure_requires_recovery(self) -> None:
        self.configure("nvidia-single")
        before = self.images.copy()
        self.fail_service = "job-consumer"
        with self.assertRaisesRegex(deployment.ReleaseError, "rollback"):
            self.perform("activate")
        self.assertEqual(self.phase(), "recovery_required")
        self.assertEqual((self.site / "current").resolve(), self.old)
        self.assertNotEqual(self.images["gateway"], before["gateway"])
        self.assertNotIn("job-consumer", self.images)
        with self.assertRaisesRegex(deployment.ReleaseError, "pending rollout"):
            release.deploy(
                self.old,
                release.release(self.old, self.old / "release.env"),
                mode="up",
                profile=deployment.read_profile(self.site / "deployment.json"),
            )
        self.fail_service = ""
        self.perform("rollback")
        self.assertEqual(self.images, before)
        self.accept()
        self.flag = "true"
        self.perform("activate")
        self.assertEqual((self.site / "current").resolve(), self.candidate)
        self.accept()

    def test_preflight_failure_never_stops_an_application(self) -> None:
        path = self.site / "deployment.json"
        saved = path.read_bytes()
        path.write_text(json.dumps({**json.loads(saved), "profile": "cpu-remote"}))
        with self.assertRaisesRegex(
            deployment.ReleaseError, "private model registration"
        ):
            self.perform("activate")
        path.write_bytes(saved)
        for field, invalid in (
            ("flag", "false"),
            ("volume", "other_postgres_data"),
            ("history", []),
            ("pending", "1"),
            ("digest", "f" * 64),
        ):
            with (
                self.subTest(field=field),
                patch.object(self, field, invalid),
                self.assertRaises(deployment.ReleaseError),
            ):
                self.perform("activate")
        self.assertFalse(self.journal.exists())
        self.assertFalse(self.commands)
        self.assertEqual((self.site / "current").resolve(), self.old)

    def test_previous_signature_is_required_even_for_recovery(self) -> None:
        self.assertIn(
            "Backup checksum mismatch",
            self.invoke(
                sys.executable,
                "-I",
                self.new,
                "--previous",
                self.package,
                "--from-revision",
                self.old.name,
                "activate",
                self.site,
                "--ingress-closed",
                "--backup",
                self.backup,
                "--backup-sha256",
                "1" * 64,
                fail=True,
            ),
        )
        self.package.with_suffix(".pyz.sig").unlink()
        self.assertIn(
            "signature",
            self.invoke(
                sys.executable,
                "-I",
                self.new,
                "--previous",
                self.package,
                "--from-revision",
                self.old.name,
                "rollback",
                self.site,
                "--ingress-closed",
                "--backup",
                self.backup,
                "--backup-sha256",
                self.digest,
                fail=True,
            ),
        )
        self.assertFalse(self.journal.exists())
