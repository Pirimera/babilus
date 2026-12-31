"""Verify production manifests and shell plans without starting containers."""

import copy
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.lib import deployment
from tools.lib import release as deploy

ENGINES = {
    "LOCAL_TEXT_TRANSPORT": "worker",
    "LLM_ENGINE": "ollama",
    "OLLAMA_URL": "http://ollama:11434",
    "VLLM_SERVER_URL": "http://vllm-llm:8000",
}


class ReleaseTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for name in ("devices", "models"):
            shutil.copytree(deploy.ROOT / "config" / name, self.root / "config" / name)
        shutil.copytree(deploy.ROOT / "deploy/compose", self.root / "deploy/compose")
        self.commit = "a" * 40
        self.manifest = self._manifest(self.commit)
        (self.root / ".release-source").write_text(self.commit)
        self.pins = deploy.release(self.root, self.manifest)
        host = patch.object(deployment, "host_platform", return_value="linux/arm64")
        host.start()
        self.addCleanup(host.stop)

    def _manifest(self, commit: str) -> Path:
        for index, role in enumerate(deploy.ROLES):
            digest = f"sha256:{index:02d}{commit[0] * 62}"
            (self.root / f"{role}.digest").write_text(digest)
        result = self.root / f"{commit}.env"
        result.write_text(deploy.manifest(commit, self.root))
        return result

    def test_invalid_release_never_selects_a_tag_or_mixed_revision(self) -> None:
        content = self.manifest.read_text()
        self.assertIn(
            "GATEWAY_IMAGE=ghcr.io/pirimera/babilus-rust-gateway@sha256:", content
        )
        for invalid in (
            content.replace("ghcr.io/pirimera/", "ghcr.io/another-owner/"),
            content.replace("@sha256:", ":latest"),
            content.replace("babilus-rust-job-consumer@", "babilus-rust-gateway@"),
            content + "SOURCE_COMMIT=bad",
            content + "OTHER=bad",
            content.replace("SOURCE_COMMIT=", "SOURCE_COMMIT=bad"),
        ):
            with self.assertRaises(deploy.ReleaseError):
                deploy.parse_manifest(invalid)
        with self.assertRaises(deploy.ReleaseError):
            deploy.release(self.root, self._manifest("b" * 40))

    def test_unrecognized_registry_rejected_also_for_rollback(self) -> None:
        raw = self.manifest.read_text()
        for count in (1, -1):
            other = raw.replace("babilus-", "unknown-", count)
            self.assertNotEqual(raw, other)
            for previous in (False, True):
                with self.assertRaises(deploy.ReleaseError):
                    deploy.parse_manifest(other, previous=previous)

    def test_rollback_changes_only_the_selected_role(self) -> None:
        previous = self._manifest("b" * 40)
        for role in ("job-consumer", "gateway"):
            result = deploy.release(self.root, self.manifest, (role, previous))
            self.assertEqual(
                [k for k in self.pins if self.pins[k] != result[k]],
                [deploy.variable(role)],
            )

    def test_store_pins_are_mandatory_except_in_an_archived_release(self) -> None:
        previous = self._manifest("b" * 40)
        legacy = "\n".join(
            line
            for line in previous.read_text().splitlines()
            if not line.startswith(("POSTGRES_IMAGE=", "VALKEY_IMAGE="))
        )
        previous.write_text(legacy)
        deploy.verify_release(self.commit, self.manifest, previous)
        result = deploy.release(self.root, self.manifest, ("gateway", previous))
        for name in ("POSTGRES_IMAGE", "VALKEY_IMAGE"):
            self.assertEqual(result[name], self.pins[name])
            with self.assertRaises(deploy.ReleaseError):
                deploy.parse_manifest(
                    f"{legacy}\n{name}={self.pins[name]}", previous=True
                )
        with self.assertRaises(deploy.ReleaseError):
            deploy.verify_release("b" * 40, previous)
        with self.assertRaises(deploy.ReleaseError):
            deploy.parse_manifest(
                self.manifest.read_text().replace(
                    "babilus-valkey@", "babilus-postgres@"
                )
            )

    def test_retired_proxy_pin_is_only_accepted_for_upgrade_checks(self) -> None:
        content = (
            self.manifest.read_text()
            + "OPS_CONSOLE_IMAGE=ghcr.io/pirimera/babilus-ops-console@sha256:"
            + "1" * 64
            + "\n"
        )
        self.assertNotIn("OPS_CONSOLE_IMAGE", self.pins)
        with self.assertRaises(deploy.ReleaseError):
            deploy.parse_manifest(content)
        self.assertIn(
            "OPS_CONSOLE_IMAGE", deploy.parse_manifest(content, previous=True)
        )
        with self.assertRaises(deploy.ReleaseError):
            deploy.parse_manifest(
                content.replace("babilus-ops-console@", "babilus-console@"),
                previous=True,
            )
        with self.assertRaisesRegex(deploy.ReleaseError, "ops-console"):
            deploy.check_running("ops-console", set())

    def test_release_before_the_web_console_is_archival_only(self) -> None:
        former = self._manifest("b" * 40)
        former.write_text(
            "".join(
                line
                for line in former.read_text().splitlines(keepends=True)
                if not line.startswith("CONSOLE_IMAGE=")
            )
        )
        deploy.verify_release(self.commit, self.manifest, former)
        deploy.release(self.root, self.manifest, ("gateway", former))
        with self.assertRaises(deploy.ReleaseError):
            deploy.parse_manifest(former.read_text())

    def test_former_store_name_is_archival_only(self) -> None:
        former = (
            self._manifest("b" * 40)
            .read_text()
            .replace("VALKEY_IMAGE=", "REDIS_IMAGE=")
            .replace("babilus-valkey@", "babilus-redis@")
        )
        self.assertIn("REDIS_IMAGE", deploy.parse_manifest(former, previous=True))
        for content, previous in (
            (former, False),
            (former + "VALKEY_IMAGE=" + self.pins["VALKEY_IMAGE"] + "\n", True),
        ):
            with self.assertRaises(deploy.ReleaseError):
                deploy.parse_manifest(content, previous=previous)

    def test_legacy_images_are_archival_only(self) -> None:
        deploy.verify_release(self.commit, self.manifest, self._manifest("b" * 40))
        for name in ("gateway", ""):
            legacy = self.root / "legacy.env"
            legacy.write_text(
                self.manifest.read_text().replace(
                    "babilus-rust-" + name, "babilus-" + name
                )
            )
            with self.assertRaises(deploy.ReleaseError):
                deploy.parse_manifest(legacy.read_text())
            old = deploy.parse_manifest(legacy.read_text(), previous=True)
            with self.assertRaises(deploy.ReleaseError):
                deploy.verify_release(self.commit, self.manifest, legacy)
            with self.assertRaises(deploy.ReleaseError):
                deploy.transition(old, self.pins)

    def test_stage_requires_one_new_rust_digest_at_same_revision(self) -> None:
        for role in deploy.RUST:
            pins = {
                **self.pins,
                deploy.variable(role): deploy.repository(role) + "@sha256:" + "c" * 64,
            }
            self.assertEqual(deploy.transition(self.pins, pins), role)
            with self.assertRaises(deploy.ReleaseError):
                deploy.transition(self.pins, {**pins, "SOURCE_COMMIT": "b" * 40})
        with self.assertRaises(deploy.ReleaseError):
            deploy.transition(self.pins, self.pins)

    def test_wrong_container_image_prevents_a_staged_transition(self) -> None:
        identifiers = "\n".join(c * 64 for c in "abcd")
        expected = "\n".join(
            f"{role} {self.pins[deploy.variable(role)]}"
            for role in (*deploy.RUST, *deploy.STORES)
        )
        with patch("subprocess.run") as run:
            run.side_effect = [
                subprocess.CompletedProcess([], 0, stdout=data)
                for data in (
                    identifiers,
                    expected,
                    identifiers,
                    expected.replace("gateway@", "rust-gateway@"),
                    identifiers,
                    expected.replace("postgres@", "other-postgres@"),
                    identifiers,
                    expected.replace("valkey@", "other-valkey@"),
                    "bad",
                )
            ]
            deploy.check_instances([], self.root, {}, self.pins)
            for _ in range(4):
                with self.assertRaises(deploy.ReleaseError):
                    deploy.check_instances([], self.root, {}, self.pins)

    def test_stage_stays_in_maintenance_and_replaces_only_the_selected_role(
        self,
    ) -> None:
        pins = {
            **self.pins,
            "JOB_CONSUMER_IMAGE": deploy.repository("job-consumer")
            + "@sha256:"
            + "c" * 64,
        }
        with (
            patch("builtins.print"),
            patch("subprocess.run") as run,
            patch.object(deploy, "verify_config"),
            patch.object(deploy, "wait_ready") as ready,
            patch.object(deploy, "check_instances") as inspected,
        ):
            run.return_value.stdout = "false"
            with self.assertRaises(deploy.ReleaseError):
                deploy.deploy(self.root, pins, mode="stage", previous=self.pins)
            self.assertEqual(run.call_count, 2)
            run.reset_mock()
            run.side_effect = [
                subprocess.CompletedProcess([], 0, stdout=data)
                for data in (
                    "{}",
                    "true",
                    "",  # no retired console in this project
                    "",
                    "",
                    "true",
                    "",
                    "\n".join(deploy.REQUIRED),
                )
            ]
            deploy.deploy(self.root, pins, mode="stage", previous=self.pins)
            ready.assert_not_called()
            self.assertEqual(
                [c.args[-1] for c in inspected.call_args_list], [self.pins, pins]
            )
        commands = [call.args[0] for call in run.call_args_list]
        self.assertEqual(commands[3][-2:], ["pull", "job-consumer"])
        self.assertEqual(commands[4][-3:], ["--no-deps", "job-consumer", "--check"])
        self.assertEqual(commands[6][-2:], ["--no-deps", "job-consumer"])
        for cmd in commands:
            self.assertNotIn(str(self.root / "deploy/compose/rust-consumer.yaml"), cmd)
            self.assertNotIn(str(self.root / "deploy/compose/rust-gateway.yaml"), cmd)
            self.assertNotIn("python", cmd)
            self.assertNotIn("gateway", cmd)

    def test_both_rust_binaries_checked_before_startup_and_probed_afterwards(
        self,
    ) -> None:
        pins = self.pins
        with (
            patch("builtins.print"),
            patch("subprocess.run") as run,
            patch.object(deploy, "verify_config"),
            patch.object(deploy, "wait_ready"),
            patch.object(deploy, "check_instances"),
            patch.object(deploy, "check_running"),
        ):
            run.return_value.stdout = json.dumps(
                {
                    "services": {
                        "llm-service": {
                            "environment": {"OLLAMA_MODEL": "qwen3:30b-a3b"}
                        }
                    }
                }
            )
            deploy.deploy(self.root, pins, mode="up")
            commands = [c.args[0] for c in run.call_args_list]
            run.reset_mock()
            deploy.deploy(self.root, pins, mode="verify-running")
            verify = [c.args[0] for c in run.call_args_list]
        self.assertEqual(commands[3][-2:], ["postgres", "valkey"])
        self.assertEqual(
            [cmd[-2:] for cmd in commands[4:6]],
            [["gateway", "--check"], ["job-consumer", "--check"]],
        )
        self.assertEqual(set(commands[6][-len(deploy.REQUIRED) :]), deploy.REQUIRED)
        self.assertEqual(
            [cmd[-2:] for cmd in commands if "--ready" in cmd],
            [["consumer", "--ready"], ["gateway", "--ready"]],
        )
        self.assertEqual(
            commands[-1][-2:], ["/usr/local/bin/babilus-gateway", "--probe"]
        )
        self.assertEqual(verify, [*commands[:2], *commands[7:]])
        for cmd in commands:
            self.assertNotIn("python", cmd)

    def test_checks_ready_value_and_missing_required_service(self) -> None:
        replies = [
            io.BytesIO(body)
            for body in (b'{"ready":"true"}', b'{"ready":false}', b'{"ready":true}')
        ]
        with (
            patch("urllib.request.urlopen", side_effect=replies) as request,
            patch("time.sleep"),
        ):
            deploy.wait_ready(18080)
        self.assertEqual(request.call_args.args[0], "http://127.0.0.1:18080/ready")
        self.assertEqual(request.call_count, 3)
        with self.assertRaises(deploy.ReleaseError):
            deploy.check_running("\n".join(deploy.REQUIRED - {"llm-service"}))

    def test_uses_complete_profile_and_checks_schema_before_recreation(self) -> None:
        with (
            patch("builtins.print"),
            patch("subprocess.run") as run,
            patch.object(deploy, "verify_config"),
            patch.object(deploy, "wait_ready"),
            patch.object(deploy, "check_running"),
            patch.object(deploy, "check_instances") as inspected,
        ):
            run.return_value.stdout = json.dumps(
                {
                    "services": {
                        "llm-service": {
                            "environment": {"OLLAMA_MODEL": "qwen3:30b-a3b"}
                        }
                    }
                }
            )
            deploy.deploy(self.root, self.pins, mode="up")
            inspected.assert_called_once()
            self.assertEqual(inspected.call_args.args[-1], self.pins)
        commands = [call.args[0] for call in run.call_args_list]
        for command in commands:
            self.assertIn("core", command)
            self.assertIn("inference", command)
            self.assertNotIn("vllm", command)
            self.assertNotIn("--remove-orphans", command)
            self.assertNotIn("rm", command)
        self.assertIn("config", commands[0])
        self.assertIn("--no-recreate", commands[3])
        self.assertEqual(commands[4][-2:], ["gateway", "--check"])
        self.assertEqual(commands[5][-2:], ["job-consumer", "--check"])
        self.assertEqual(set(commands[6][-len(deploy.REQUIRED) :]), deploy.REQUIRED)
        self.assertEqual(commands[-2][-2:], ["show", "qwen3:30b-a3b"])
        self.assertEqual(commands[-1][-1], "--probe")

    def test_failed_schema_check_does_not_recreate_any_role(self) -> None:
        ok = subprocess.CompletedProcess(["compose"], 0, stdout="{}")
        with (
            patch(
                "subprocess.run",
                side_effect=[ok, ok, ok, subprocess.CalledProcessError(1, "check")],
            ) as run,
            patch.object(deploy, "verify_config"),
            self.assertRaises(subprocess.CalledProcessError),
        ):
            deploy.deploy(self.root, self.pins, mode="rollback", role="job-consumer")
        self.assertEqual(
            run.call_args_list[1].args[0][-3:], ["ps", "--all", "--services"]
        )
        self.assertEqual(run.call_args_list[2].args[0][-2:], ["pull", "job-consumer"])
        self.assertIn("job-consumer", run.call_args.args[0])
        self.assertNotIn("gateway", run.call_args.args[0])

    def test_real_compose_resolution_does_not_need_a_running_engine(self) -> None:
        if not shutil.which("docker"):
            self.skipTest("Install Docker Compose for offline release validation")
        (self.root / ".job-keys.env").touch()
        (self.root / ".env").write_text(
            "POSTGRES_PASSWORD=isolated-db-password\n"
            "PLATFORM_ADMIN_KEY=isolated-admin-key\n"
            "DEVICE_PROFILE=dgx-spark-gb10\n"
        )
        config = deploy.verify_config
        with (
            patch.dict(
                os.environ,
                {"PATH": os.environ["PATH"], "HOME": str(self.root)},
                clear=True,
            ),
            patch.object(deploy, "verify_config", wraps=config) as checked,
        ):
            deploy.deploy(self.root, self.pins, mode="check")
        document = json.loads(checked.call_args.args[0])
        services = document["services"]
        for name in ("postgres", "valkey"):
            self.assertEqual(services[name]["image"], self.pins[deploy.variable(name)])
            with (
                patch.dict(services[name], {"image": f"{name}@sha256:" + "f" * 64}),
                self.assertRaises(deploy.ReleaseError),
            ):
                config(json.dumps(document), self.pins, native=False)
        self.assertIn(services["job-consumer"]["stop_grace_period"], ("2m35s", "155s"))
        self.assertNotEqual(
            services["gateway"]["image"], services["job-consumer"]["image"]
        )
        for role, flags in (
            ("gateway", ("LLM_MOCK", "VLM_MOCK")),
            ("job-consumer", ("LLM_MOCK", "VLM_MOCK")),
            ("llm-service", ("LLM_MOCK",)),
            ("vlm-service", ("VLM_MOCK",)),
        ):
            environment = services[role]["environment"]
            for flag in flags:
                self.assertEqual(environment[flag], "false")
                with (
                    patch.dict(environment, {flag: "true"}),
                    self.assertRaises(deploy.ReleaseError),
                ):
                    config(json.dumps(document), self.pins, native=False)
        for role in ("gateway", "job-consumer"):
            environment = services[role]["environment"]
            self.assertEqual(
                {key: environment[key] for key in deploy.TEXT_ENGINES}, ENGINES
            )
        self.assertEqual(
            services["llm-service"]["environment"]["VLLM_LLM_URL"],
            "http://vllm-llm:8000/v1",
        )
        for roles in (["llm-service"], ["gateway", "job-consumer"]):
            changed = copy.deepcopy(document)
            for role in roles:
                changed["services"][role]["environment"]["LLM_ENGINE"] = "vllm"
            with self.subTest(roles=roles), self.assertRaises(deploy.ReleaseError):
                config(json.dumps(changed), self.pins, native=False)

    def test_site_engine_settings_reach_every_text_role(self) -> None:
        if not shutil.which("docker"):
            self.skipTest("Install Docker Compose for offline release validation")
        (self.root / ".job-keys.env").touch()
        base = (
            "POSTGRES_PASSWORD=isolated-db-password\n"
            "PLATFORM_ADMIN_KEY=isolated-admin-key\n"
            "DEVICE_PROFILE=dgx-spark-gb10\n"
        )
        site = {
            "LOCAL_TEXT_TRANSPORT": "direct",
            "OLLAMA_URL": "http://ollama-b:11434",
            "VLLM_SERVER_URL": "http://vllm-b:9000",
        }
        config = deploy.verify_config
        with (
            patch.dict(
                os.environ,
                {"PATH": os.environ["PATH"], "HOME": str(self.root)},
                clear=True,
            ),
            patch.object(deploy, "verify_config", wraps=config) as checked,
        ):
            text = base + "".join(f"{key}={value}\n" for key, value in site.items())
            (self.root / ".env").write_text(text)
            deploy.deploy(self.root, self.pins, mode="check")
            services = json.loads(checked.call_args.args[0])["services"]
            for role in ("gateway", "job-consumer"):
                environment = services[role]["environment"]
                self.assertEqual(
                    {key: environment[key] for key in deploy.TEXT_ENGINES},
                    {**ENGINES, **site},
                )
            self.assertEqual(
                services["llm-service"]["environment"]["VLLM_LLM_URL"],
                "http://vllm-b:9000/v1",
            )
            # An empty assignment means the default, as for the other settings.
            (self.root / ".env").write_text(base + "LLM_ENGINE=\nOLLAMA_URL=\n")
            deploy.deploy(self.root, self.pins, mode="check")
            for bad in (
                "VLLM_LLM_URL=http://other:8000/v1",
                "LOCAL_TEXT_TRANSPORT=Direct",
                "LLM_ENGINE=auto",
            ):
                (self.root / ".env").write_text(f"{base}{bad}\n")
                with self.subTest(bad=bad), self.assertRaises(deploy.ReleaseError):
                    deploy.deploy(self.root, self.pins, mode="check")

    def test_text_engine_settings_must_agree(self) -> None:
        def check(changes: dict[str, dict[str, str]], offline: bool = False) -> None:
            services = {
                role: {"environment": {**ENGINES, **changes.get(name, {})}}
                for name, role in (
                    ("gateway", "gateway"),
                    ("consumer", "job-consumer"),
                )
            }
            if "worker" in changes:
                services["llm-service"] = {"environment": changes["worker"]}
            deploy.verify_text_engines(services, offline=offline)

        def both(**settings: str) -> dict[str, dict[str, str]]:
            return {"gateway": settings, "consumer": settings}

        former = {"VLLM_LLM_URL": "http://vllm-llm:8000/v1"}
        check({"worker": former})
        check({"worker": {"VLLM_LLM_URL": "http://vllm-llm:8000/v1/"}})
        # A CPU site has no worker, so its unused former address is harmless.
        check(both(VLLM_LLM_URL="http://other:8000/v1"))
        check(both(LLM_ENGINE="unused"))
        check(both(LOCAL_TEXT_TRANSPORT="direct", LLM_ENGINE="AUTO"))
        remote = {"OLLAMA_URL": "http://other:11434"}
        check(both(**remote), offline=True)
        rejected: list[dict[str, dict[str, str]]] = [
            {role: {key: value}}
            for role in ("gateway", "consumer")
            for key in deploy.TEXT_ENGINES
            for value in ("", "different")
        ]
        rejected += [
            both(LOCAL_TEXT_TRANSPORT="other"),
            both(LOCAL_TEXT_TRANSPORT="direct", LLM_ENGINE="other"),
            {"worker": {"VLLM_LLM_URL": "http://other:8000/v1"}},
            {"worker": {"VLLM_LLM_URL": "http://vllm-llm:8000//v1"}},
            {"worker": former, "gateway": {"VLLM_LLM_URL": "http://other:8000/v1"}},
        ]
        for changes in rejected:
            with self.subTest(changes=changes), self.assertRaises(deploy.ReleaseError):
                check(changes)
        with self.assertRaises(deploy.ReleaseError):
            check(both(LOCAL_TEXT_TRANSPORT="direct", **remote), offline=True)
