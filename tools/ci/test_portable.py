"""Build from synthetic Git history and install offline with no Git on the target."""

import fcntl
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from deploy.install.first_run import start
from tests.fixtures.remote import certificate
from tools.lib import deployment, release
from tools.lib.test_rust_compose import manifest
from tools.release import build_bundle


class PortableFixture(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.site = self.root / "site"
        self.src = self.root / "source"
        self.src.mkdir()
        self.assertTrue(
            {
                "LICENSE",
                "NOTICE",
                "DEPENDENCIES.md",
                "packages/babilus-runtime/THIRD_PARTY.md",
            }
            <= build_bundle.FILES
        )
        for name in build_bundle.FILES:
            target = self.src / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(release.ROOT / name, target)
        for name in ("config/schemas", "database/migrations"):
            shutil.copytree(release.ROOT / name, self.src / name)
        # Even tracked tenant data and local credentials must not enter the package.
        (self.src / "config/tenants").mkdir()
        (self.src / "config/tenants/private.yaml").write_text("fixture-personal-data")
        (self.src / ".env").write_text("fixture-private-environment")
        self.git("init", "-q")
        self.git("add", "-f", ".")
        self.signer = self.root / "test-signing-key"
        self.signers = self.root / "allowed_signers"
        subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", self.signer],
            check=True,
        )
        self.signers.write_text(
            "babilus-release " + self.signer.with_suffix(".pub").read_text()
        )
        self.revisions: dict[Path, str] = {}
        self.package = self.build("initial")
        binaries = self.root / "bin"
        binaries.mkdir()
        for command in ("bash", "dirname", "realpath", "docker", "ssh-keygen"):
            path = shutil.which(command)
            assert path
            (binaries / command).symlink_to(path)
        # Use the test interpreter without putting its package-management tools on PATH.
        python = binaries / "python3"
        python.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n')
        python.chmod(0o755)
        self.env = {
            "PATH": str(binaries),
            "HOME": str(self.root),
            "DOCKER_HOST": f"unix://{self.root}/no-engine.sock",
            "PYTHONDONTWRITEBYTECODE": "1",
        }

    def git(self, *args: str) -> str:
        return subprocess.check_output(
            [
                "git",
                "-c",
                "user.name=fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            cwd=self.src,
            text=True,
            env={
                "PATH": os.environ["PATH"],
                "HOME": str(self.root),
                "GIT_CONFIG_NOSYSTEM": "1",
            },
        ).strip()

    def build(self, name: str, *, stores: bool = False) -> Path:
        self.git("commit", "-qm", name)
        commit = self.git("rev-parse", "HEAD")
        pins = {**manifest(), "SOURCE_COMMIT": commit}
        for role in ("gateway", "job-consumer", *(release.STORES if stores else ())):
            ref = release.variable(role)
            pins[ref] = (
                pins[ref].split("@")[0]
                + "@sha256:"
                + hashlib.sha256((role + commit).encode()).hexdigest()
            )
        path = self.root / "release.env"
        path.write_text("".join(f"{k}={v}\n" for k, v in pins.items()))
        package = build_bundle.build(self.src, commit, path, self.root / name)
        self.sign(package, commit)
        return package

    def sign(self, package: Path, revision: str) -> None:
        self.revisions[package] = revision
        subprocess.run(
            [
                "ssh-keygen",
                "-Y",
                "sign",
                "-f",
                self.signer,
                "-n",
                "babilus-release-v1",
                package,
            ],
            capture_output=True,
            check=True,
        )

    def invoke(self, *args: str | Path, fail: bool = False) -> str:
        if args[0] == sys.executable and str(args[2]).endswith(".pyz"):
            package = Path(args[2])
            args = (
                sys.executable,
                "-I",
                release.ROOT / "deploy/install/babilusctl.py",
                "--package",
                package,
                "--revision",
                self.revisions[package],
                "--signers",
                self.signers,
                *args[3:],
            )
        proc = subprocess.run(
            args,
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode == 0, not fail, proc.stderr)
        for marker in ("fixture-secret", "fixture-personal", "fixture-private"):
            self.assertNotIn(marker, proc.stdout + proc.stderr)
        return proc.stdout + proc.stderr

    def fresh(self) -> None:
        self.invoke(
            sys.executable,
            "-I",
            self.package,
            "install",
            "--profile",
            "cpu-cloud",
            self.site,
        )


class StartupTests(unittest.TestCase):
    def test_startup_order_and_failure(self) -> None:
        launch = Path("/site/launch")
        with patch("deploy.install.first_run.subprocess.run") as run:
            start(launch, {})
            self.assertEqual(
                [c.args[0] for c in run.call_args_list],
                [[launch, "up"], [launch, "verify-running"]],
            )
            run.reset_mock()
            run.return_value.returncode = 0
            start(launch, {"text:test": "MIT", "vision:test": "MIT"})
            self.assertEqual(
                [c.args[0][-1] for c in run.call_args_list],
                ["ollama", "list", "text:test", "vision:test", "up", "verify-running"],
            )
            run.reset_mock()
            run.side_effect = subprocess.CalledProcessError(1, "up")
            with self.assertRaises(subprocess.CalledProcessError):
                start(launch, {})
            run.assert_called_once_with([launch, "up"], check=True)


class FirstRunTests(PortableFixture):
    def setUp(self) -> None:
        super().setUp()
        for script in ("babilusctl.py", "first_run.py"):
            shutil.copyfile(
                release.ROOT / "deploy/install" / script, self.root / script
            )
        self.revision = self.root / "revision"
        self.revision.write_text(self.revisions[self.package] + "\n")
        self.setup_command = (
            sys.executable,
            "-I",
            self.root / "first_run.py",
            "--package",
            self.package,
            self.site,
            "--profile",
        )

    def test_prepares_console_and_preserves_existing_site(self) -> None:
        result = self.invoke(
            *self.setup_command,
            "cpu-cloud",
            "--gateway-port",
            "18080",
            "--console-port",
            "18091",
        )
        self.assertIn("Validated 5 services", result)
        self.assertIn("http://127.0.0.1:18091", result)
        self.assertIn("console-setup admin", result)
        self.assertNotIn("Startup verified", result)
        profile = json.loads((self.site / "deployment.json").read_text())
        self.assertEqual(profile["gateway_port"], 18080)
        self.assertEqual(profile["web_console_port"], 18091)
        keys = self.site / ".console-keys.env"
        original = keys.read_text()
        self.assertIn("CONSOLE_ORIGIN=http://127.0.0.1:18091", original)
        self.assertEqual(keys.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("CONSOLE_SECRET_KEYS", result)
        self.invoke(*self.setup_command, "cpu-cloud", "--start", fail=True)
        self.assertEqual(original, keys.read_text())
        self.assertIn(
            "Validated 5 services",
            self.invoke(
                self.site / "current/tools/release/production-stack-up.sh", "check"
            ),
        )

    def test_remote_keeps_one_origin_and_protects_registration(self) -> None:
        _, settings = certificate(self.root)
        private = self.root / "private.env"
        private.write_text("".join(f"{k}={v}\n" for k, v in settings.items()))
        private.chmod(0o600)
        result = self.invoke(
            *self.setup_command,
            "cpu-remote",
            "--remote-env",
            private,
            "--console-port",
            "18091",
        )
        keys = (self.site / ".console-keys.env").read_text()
        self.assertEqual(keys.count("CONSOLE_ORIGIN="), 1)
        self.assertIn("CONSOLE_ORIGIN=http://127.0.0.1:18091", keys)
        self.assertNotIn("synthetic-remote-token", result)

    def test_failed_checks_do_not_select_a_site(self) -> None:
        for options in (("cpu-cloud", "--console-port", "3080"), ("cpu-remote",)):
            self.invoke(*self.setup_command, *options, fail=True)
            self.assertFalse(self.site.exists())
        self.revision.write_text("0" * 40)
        self.assertIn(
            "approved revision",
            self.invoke(*self.setup_command, "cpu-cloud", fail=True),
        )
        self.revision.write_text(self.revisions[self.package])
        self.package.with_suffix(".pyz.sig").write_text("wrong")
        self.assertIn(
            "signature", self.invoke(*self.setup_command, "cpu-cloud", fail=True)
        )
        self.package.write_bytes(b"damaged")
        self.assertIn(
            "Checksum mismatch",
            self.invoke(*self.setup_command, "cpu-cloud", fail=True),
        )
        self.assertFalse(self.site.exists())
        self.assertFalse(list(self.root.glob(".first-run-*")))


class PortableReleaseTests(PortableFixture):
    def test_signed_gpu_check_is_independent_of_the_site(self) -> None:
        for device in ("rtx-4090-24gb", "cloud-gpu-l40s-48gb", "h100-80gb-x4"):
            result = json.loads(
                self.invoke(
                    sys.executable, "-I", self.package, "check-gpu", "--device", device
                )
            )
            self.assertEqual(result["source_commit"], self.revisions[self.package])
            self.assertEqual(result["support"], "qualification-only")
            self.assertEqual(set(result["services"]), {"ollama", "llm-service"})
            self.assertNotIn("results", result)
        self.invoke(
            sys.executable,
            "-I",
            self.package,
            "qualify-gpu",
            "--device",
            "rtx-4090-24gb",
            "--models",
            self.root / "missing",
            "--model-sha256",
            "f" * 64,
            "--quantization",
            "Q4_K_M",
            fail=True,
        )
        self.assertFalse(self.site.exists())

    def test_remote_registration_is_private_and_checked_offline(self) -> None:
        path = self.root / "registration.env"
        _, settings = certificate(self.root)
        args = (
            sys.executable,
            "-I",
            self.package,
            "install",
            "--profile",
            "cpu-remote",
            "--remote-env",
            path,
            self.site,
        )
        private = "".join(f"{key}={value}\n" for key, value in settings.items())
        for mode, config in (
            (0o644, private),
            (0o600, private + "UNEXPECTED=value\n"),
            (0o600, private.replace("127.0.0.1", "169.254.169.254")),
            (0o600, private.replace("model.test", "model.test/override")),
            (0o600, private.replace("synthetic-remote-token", "")),
        ):
            path.write_text(config)
            path.chmod(mode)
            self.assertNotIn("synthetic-remote-token", self.invoke(*args, fail=True))
            self.assertFalse(self.site.exists())
        path.write_text(private)
        self.assertNotIn("synthetic-remote-token", self.invoke(*args))
        launch = self.site / "current/tools/release/production-stack-up.sh"
        self.assertIn("Validated 5 services", self.invoke(launch, "check"))
        self.assertNotIn("synthetic-remote-token", self.invoke(launch, "plan"))
        self.assertIn(private, (self.site / ".env").read_text())
        keyring = self.site / ".console-keys.env"
        self.assertEqual(keyring.stat().st_mode & 0o777, 0o600)
        self.assertIn("CONSOLE_ORIGIN=http://127.0.0.1:3091", keyring.read_text())
        link = self.site / "current/.console-keys.env"
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.resolve(), keyring.resolve())
        upgrade: list[str | Path] = [
            sys.executable,
            "-I",
            self.package,
            "upgrade",
            self.site,
        ]
        keyring.unlink()
        self.assertIn("Missing Console keyring", self.invoke(*upgrade, fail=True))
        self.assertFalse(keyring.exists())
        link.unlink()
        self.assertIn("Changed Console keyring link", self.invoke(*upgrade, fail=True))

    def test_rejects_wrong_revision_signer_and_modified_code_before_import(
        self,
    ) -> None:
        original = self.revisions[self.package]
        self.revisions[self.package] = "b" * 40
        self.assertIn(
            "approved revision",
            self.invoke(sys.executable, "-I", self.package, "info", fail=True),
        )
        self.revisions[self.package] = original
        allowed = self.signers.read_text()
        self.signers.write_text(allowed.replace("babilus-release", "other-identity"))
        self.assertIn(
            "signature",
            self.invoke(sys.executable, "-I", self.package, "info", fail=True),
        )
        self.signers.write_text(allowed)
        with zipfile.ZipFile(self.package, "a") as archive:
            archive.writestr("unexpected.txt", "unsigned change")
        self.assertIn(
            "signature",
            self.invoke(
                sys.executable,
                "-I",
                self.package,
                "install",
                "--profile",
                "cpu-cloud",
                self.site,
                fail=True,
            ),
        )
        self.assertFalse(self.site.exists())
        self.package.with_suffix(".pyz.sig").unlink()
        self.assertIn(
            "signature",
            self.invoke(sys.executable, "-I", self.package, "info", fail=True),
        )

    def test_committed_inputs_only_and_reproducible_archive(self) -> None:
        (self.src / "config/devices/profiles.yaml").write_text(
            "fixture-private-override"
        )
        same = build_bundle.build(
            self.src,
            self.git("rev-parse", "HEAD"),
            self.root / "release.env",
            self.root / "repeat",
        )
        self.assertEqual(self.package.read_bytes(), same.read_bytes())
        expected = hashlib.sha256(same.read_bytes()).hexdigest()
        self.assertEqual(
            same.with_suffix(".pyz.sha256").read_text(), f"{expected}  babilus.pyz\n"
        )
        self.sign(same, self.git("rev-parse", "HEAD"))
        report = json.loads(self.invoke(sys.executable, "-I", same, "info"))
        self.assertEqual(report["source_commit"], self.git("rev-parse", "HEAD"))
        self.assertEqual(report["profiles"]["cpu-cloud"], list(deployment.PLATFORMS))
        with zipfile.ZipFile(same) as archive:
            self.assertFalse(
                any(
                    name.startswith(("config/tenants/", "apps/", ".git/"))
                    for name in archive.namelist()
                )
            )
            self.assertNotIn(".env", archive.namelist())
            self.assertNotIn(".job-keys.env", archive.namelist())
            self.assertNotIn(".console-keys.env", archive.namelist())
            for name in archive.namelist():
                self.assertNotIn(b"fixture-private", archive.read(name))
        with self.assertRaises(deployment.ReleaseError):
            build_bundle.build(
                self.src, "b" * 40, self.root / "release.env", self.root / "wrong"
            )

    def test_upgrade_keeps_site_identity_keys_and_operator_edits(self) -> None:
        self.fresh()
        active = self.site / "current"
        original = active.resolve()
        self.assertFalse((active / "apps/training").exists())
        self.assertFalse((active / ".git").exists())
        for private in (".env", ".job-keys.env"):
            self.assertEqual((self.site / private).stat().st_mode & 0o777, 0o600)
        launch = active / "tools/release/production-stack-up.sh"
        self.assertIn("Validated 4 services", self.invoke(launch, "check"))
        profile = self.site / "deployment.json"
        profile.write_text(
            json.dumps({**json.loads(profile.read_bytes()), "console_port": 19090})
        )
        subprocess.run(
            [sys.executable, active / "deploy/install/init-console-keys.py", self.site],
            check=True,
        )
        with (self.site / ".console-keys.env").open("a") as env:
            env.write("CONSOLE_ORIGIN=http://127.0.0.1:19090\n")
        with (self.site / ".env").open("a") as env:
            env.write("OPENAI_API_KEY=fixture-secret\n")
        custom = self.site / "config/tenants/own.yaml"
        custom.write_text("fixture-personal-data\n")
        catalog = self.site / "config/devices/profiles.yaml"
        with catalog.open("a") as file:
            file.write("# local edit\n")
        (self.site / "data/retained").write_text("data")
        keep = [
            profile,
            custom,
            catalog,
            *(
                self.site / n
                for n in (
                    ".env",
                    ".job-keys.env",
                    ".console-keys.env",
                    ".compose-project",
                    "data/retained",
                )
            ),
        ]
        before = [p.read_bytes() for p in keep]
        with (self.src / "config/devices/profiles.yaml").open("a") as file:
            file.write("# new default\n")
        self.git("add", "config/devices/profiles.yaml")
        new = self.build("upgrade")
        for _ in range(2):
            self.invoke(sys.executable, "-I", new, "upgrade", self.site)
            self.assertEqual(before, [p.read_bytes() for p in keep])
        self.assertEqual(original, active.resolve())
        staged = self.site / "releases" / self.revisions[new]
        self.assertIn(
            "Only the selected release",
            self.invoke(
                staged / "tools/release/production-stack-up.sh", "up", fail=True
            ),
        )
        self.assertTrue(original.exists())
        self.assertIn(
            "new default",
            (staged / "defaults/config/devices/profiles.yaml").read_text(),
        )
        self.assertIn("Validated 5 services", self.invoke(launch, "check"))
        plan = json.loads(self.invoke(launch, "plan"))
        self.assertEqual(plan["ports"]["console"], "127.0.0.1:19090:3091")
        self.assertEqual(
            plan["storage"]["gateway"]["/host/root/opt/babilus"]["source"], "data"
        )
        report = json.loads(
            self.invoke(
                sys.executable, "-I", staged / "tools/diagnostics/release_inventory.py"
            )
        )
        self.assertEqual(report["source_commit"], self.git("rev-parse", "HEAD"))
        self.assertEqual(report["deployment_profile"], "cpu-cloud")

    def test_failed_upgrade_does_not_switch_or_create_keys(self) -> None:
        self.fresh()
        current = (self.site / "current").resolve()
        profile = self.site / "deployment.json"
        saved = profile.read_bytes()
        profile.write_text(json.dumps({**json.loads(saved), "platform": "linux/386"}))
        self.invoke(sys.executable, "-I", self.package, "upgrade", self.site, fail=True)
        profile.write_bytes(saved)
        # Simulate a new candidate with a bad published port.
        layer = self.src / "deploy/compose/control.yaml"
        layer.write_text(layer.read_text().replace(":-127.0.0.1", ":-0.0.0.0"))
        self.git("add", "deploy/compose/control.yaml")
        new = self.build("invalid")
        self.assertIn(
            "loopback",
            self.invoke(sys.executable, "-I", new, "upgrade", self.site, fail=True),
        )
        self.assertEqual((self.site / "current").resolve(), current)
        self.assertEqual(list((self.site / "releases").iterdir()), [current])
        keyring = self.site / ".job-keys.env"
        keyring.write_text(
            'JOB_SECRET_ACTIVE_VERSION=v1\nJOB_SECRET_KEYS={"v1":"YQ=="}\n'
        )
        self.assertIn(
            "Invalid job key",
            self.invoke(
                sys.executable, "-I", self.package, "upgrade", self.site, fail=True
            ),
        )
        keyring.unlink()
        self.invoke(sys.executable, "-I", self.package, "upgrade", self.site, fail=True)
        self.invoke(
            sys.executable,
            "-I",
            self.package,
            "install",
            "--profile",
            "cpu-cloud",
            self.site,
            fail=True,
        )
        self.assertFalse(keyring.exists())

    def test_legacy_training_is_opt_in_and_existing_environments_are_refreshed(
        self,
    ) -> None:
        bundle = self.src / "deploy/releases/runtime-bundle.txt"
        bundle.parent.mkdir()
        bundle.write_text("tools/lib/release.py\ntools/lib/deployment.py\n")
        sync = self.src / "tools/dev/sync-python.py"
        sync.parent.mkdir()
        sync.write_text(
            "import sys\nfrom pathlib import Path\n"
            "assert sys.argv[1:3] == ['training', '--environment']\n"
            "file = Path(sys.argv[3]) / 'bin/python'\n"
            "file.parent.mkdir(parents=True, exist_ok=True)\n"
            "file.touch(mode=0o755)\n"
            "with file.open('a') as log: log.write('synced\\n')\n"
        )
        python = self.site / "apps/training/.venv/bin/python"
        for opt_in, calls in (("false", 0), ("true", 1), ("false", 2)):
            subprocess.run(
                [
                    "bash",
                    "-ec",
                    'source "$1"; babilus_install_release "$2" "$3" "$4"',
                    "bash",
                    release.ROOT / "tools/lib/install-runtime-bundle.sh",
                    self.site,
                    self.src,
                    self.root / "release.env",
                ],
                check=True,
                capture_output=True,
                env={
                    "HOME": str(self.root),
                    "BABILUS_INSTALL_TRAINING": opt_in,
                    "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}",
                },
            )
            self.assertTrue((self.site / "release.env").exists())
            if calls:
                self.assertEqual(python.read_text(), "synced\n" * calls)
            else:
                self.assertFalse(python.exists())

    def test_upgrade_rejects_rewritten_migrations_and_project_override(self) -> None:
        self.fresh()
        current = (self.site / "current").resolve()
        self.env["COMPOSE_PROJECT"] = "different-project"
        self.assertIn(
            "conflicting portable Compose project",
            self.invoke(
                sys.executable, "-I", self.package, "upgrade", self.site, fail=True
            ),
        )
        del self.env["COMPOSE_PROJECT"]
        migrations = self.src / "database/migrations"
        with min(migrations.glob("*.sql")).open("a") as migration:
            migration.write("-- changed historical migration\n")
        self.git("add", "database/migrations")
        candidate = self.build("rewrite")
        self.assertIn(
            "Migration history is incompatible",
            self.invoke(
                sys.executable, "-I", candidate, "upgrade", self.site, fail=True
            ),
        )
        self.assertEqual((self.site / "current").resolve(), current)
        self.assertEqual(list((self.site / "releases").iterdir()), [current])

    def test_corruption_and_overlapping_updates_are_rejected(self) -> None:
        damaged = self.root / "changed.pyz"
        with zipfile.ZipFile(self.package) as src, zipfile.ZipFile(damaged, "w") as out:
            for name in src.namelist():
                out.writestr(
                    name, b"changed" if name == "release.env" else src.read(name)
                )
        self.sign(damaged, self.revisions[self.package])
        self.assertIn(
            "checksum",
            self.invoke(
                sys.executable,
                "-I",
                damaged,
                "install",
                "--profile",
                "cpu-cloud",
                self.site,
                fail=True,
            ),
        )
        self.assertFalse(self.site.exists())
        self.fresh()
        fd = os.open(self.site, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            self.invoke(
                sys.executable, "-I", self.package, "upgrade", self.site, fail=True
            )
        finally:
            os.close(fd)
        (self.site / "current/database/schema/init.sql").write_text("unexpected change")
        self.assertIn(
            "changed",
            self.invoke(
                sys.executable, "-I", self.package, "upgrade", self.site, fail=True
            ),
        )
