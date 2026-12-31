"""Resolve synthetic release targets with Compose config and no Docker Engine."""

import copy
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from tests.fixtures.remote import certificate
from tools.lib import deployment as dp
from tools.lib import release
from tools.lib.test_rust_compose import manifest

EXAMPLES = release.ROOT / "deploy/profiles"


class DeploymentTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.profile = self.root / "target.json"
        self.catalog = Path("config/devices/profiles.yaml")
        (self.root / self.catalog.parent).mkdir(parents=True)
        shutil.copyfile(release.ROOT / self.catalog, self.root / self.catalog)
        self.registry = self.root / "config/models/registry.yaml"
        self.registry.parent.mkdir()
        shutil.copyfile(release.ROOT / "config/models/registry.yaml", self.registry)
        shutil.copytree(release.ROOT / "deploy/compose", self.root / "deploy/compose")
        (self.root / ".release-source").write_text("a" * 40)
        env = patch.dict(
            os.environ,
            {
                "PATH": os.environ["PATH"],
                "HOME": str(self.root),
                "DOCKER_HOST": f"unix://{self.root}/no-engine.sock",
            },
            clear=True,
        )
        env.start()
        self.addCleanup(env.stop)

    def target(self, name: str = "cpu-cloud", **changes: Any) -> dp.Profile:
        spec = json.loads((EXAMPLES / f"{name}.json").read_text())
        self.profile.write_text(json.dumps({**spec, **changes}))
        return dp.read_profile(self.profile)

    def settings(self, device: str, extra: str = "", *, console: bool = False) -> None:
        (self.root / ".job-keys.env").touch()
        if console and not (self.root / ".console-keys.env").exists():
            (self.root / ".console-keys.env").write_text(
                'CONSOLE_ORIGIN=http://127.0.0.1:3091\nCONSOLE_SECRET_KEYS={"v1":"synthetic"}\n'
            )
        (self.root / ".env").write_text(
            f"DEVICE_PROFILE={device}\nPOSTGRES_PASSWORD=private-password\n"
            f"PLATFORM_ADMIN_KEY=private-key\n{extra}"
        )

    def render(
        self, profile: dp.Profile, pins: dict[str, str], *, add_keys: bool = True
    ) -> dict[str, Any]:
        extra = ""
        if profile.name == "cpu-remote":
            _, settings = certificate(self.root)
            extra = "".join(f"{key}={value}\n" for key, value in settings.items())
        self.settings(
            profile.device, extra, console=add_keys and profile.console_port is not None
        )
        with (
            patch.object(
                release, "verify_config", wraps=release.verify_config
            ) as checked,
            patch("builtins.print"),
        ):
            release.deploy(self.root, pins, mode="check", profile=profile)
        document: dict[str, Any] = json.loads(checked.call_args.args[0])
        return document

    def test_demo_is_restricted_to_the_checkout_launcher(self) -> None:
        source = EXAMPLES / "demo.json"
        with self.assertRaisesRegex(dp.ReleaseError, "demo"):
            dp.read_profile(source)
        path = self.root / "deploy/profiles/demo.json"
        path.parent.mkdir()
        shutil.copyfile(source, path)
        for arch in ("amd64", "arm64"):
            with patch.object(dp, "host_platform", return_value=f"linux/{arch}"):
                self.assertEqual(
                    dp.read_demo_profile(self.root), dp.DemoProfile(f"linux/{arch}")
                )
        spec = json.loads(source.read_text())
        for change in (
            {"profile": "cpu-cloud"},
            {"device_profile": "vps-cpu"},
            {"offline": False},
            {"access": "public"},
            {"platform": "linux/amd64"},
            {"gateway_port": 3080},
            {"console_port": 3090},
            {"version": True},
        ):
            path.write_text(json.dumps({**spec, **change}))
            with self.subTest(change=change), self.assertRaises(dp.ReleaseError):
                dp.read_demo_profile(self.root)

    def test_demo_cannot_override_a_release_environment(self) -> None:
        profile = self.target()
        pins = manifest()
        plan = dp.resolve(self.root, profile, pins)
        with (
            patch.dict(os.environ, {"BABILUS_DEPLOYMENT_PROFILE": "demo"}),
            self.assertRaisesRegex(dp.ReleaseError, "demo"),
        ):
            release.compose_context(self.root, pins, plan)
        doc = self.render(profile, pins)
        for role in ("gateway", "job-consumer"):
            changed = copy.deepcopy(doc)
            changed["services"][role]["environment"]["BABILUS_DEPLOYMENT_PROFILE"] = (
                " DeMo "
            )
            with self.assertRaisesRegex(dp.ReleaseError, "demo"):
                release.verify_config(
                    json.dumps(changed), pins, native=False, plan=plan, root=self.root
                )

    def test_cpu_matrix_resolves_only_selected_pins_and_no_worker_files(self) -> None:
        for file in ("prod", "inference", "gpu"):
            (self.root / f"deploy/compose/{file}.yaml").unlink()
        for name in dp.CPU:
            for arch in dp.PLATFORMS:
                with self.subTest(name=name, arch=arch):
                    profile = self.target(name, platform=arch, gateway_port=18080)
                    all_pins = manifest()
                    fields = {
                        "SOURCE_COMMIT",
                        *(dp.variable(role) for role in profile.roles),
                    }
                    text = "".join(f"{key}={all_pins[key]}\n" for key in sorted(fields))
                    pins = release.parse_manifest(text, preview=profile)
                    with self.assertRaises(dp.ReleaseError):
                        release.parse_manifest(text)
                    config = self.render(profile, pins)
                    services = config["services"]
                    self.assertEqual(set(services), set(profile.roles.values()))
                    self.assertEqual(len(services), 5 if profile.console_port else 4)
                    self.assertEqual(
                        services["gateway"]["ports"][0]["published"], "18080"
                    )
                    self.assertNotIn("ollama_data", config["volumes"])
                    self.assertTrue(
                        all("deploy" not in service for service in services.values())
                    )
                    plan = dp.resolve(self.root, profile, pins)
                    self.assertEqual(
                        plan.layers,
                        [
                            "control",
                            *(["web-console"] if profile.console_port else []),
                        ],
                    )
                    self.assertEqual(plan.gpu, {})
                    self.assertIsNone(plan.model)
                    summary = json.dumps(plan.summary(pins["SOURCE_COMMIT"]))
                    self.assertNotIn("private-password", summary)
                    self.assertNotIn("private-key", summary)
                    self.assertNotIn("synthetic-remote-token", summary)
                    for role, service in services.items():
                        self.assertEqual(
                            "BABILUS_REMOTE_TOKEN" in service.get("environment", {}),
                            name == "cpu-remote"
                            and role in ("gateway", "job-consumer"),
                        )

    def test_legacy_gb10_and_ci_have_different_reservations(self) -> None:
        profile = self.target("nvidia-single")
        self.assertEqual(profile, dp.read_profile(None))
        pins = manifest()
        doc = self.render(profile, pins)
        plan = dp.resolve(self.root, profile, pins)
        self.assertEqual(plan.layers, ["prod", "inference", "gpu"])
        self.assertEqual(set(plan.images), release.REQUIRED)
        self.assertEqual(plan.gpu, {"ollama": 1, "vlm-service": 1})
        self.assertEqual(plan.model, "qwen3:30b-a3b")
        native = dp.read_profile(None, native=True)
        self.assertEqual(native.layers(), ["prod", "inference", "web-console"])
        self.assertFalse(dp.resolve(self.root, native, pins).gpu)
        services = doc["services"]
        for service in plan.gpu:
            reservation = services[service]["deploy"]["resources"]["reservations"]
            for bad in (
                [],
                [{"driver": "nvidia", "capabilities": ["gpu"], "count": 2}],
            ):
                with (
                    patch.dict(reservation, {"devices": bad}),
                    self.assertRaises(dp.ReleaseError),
                ):
                    dp.verify_topology(doc, plan)
        services["ollama"]["image"] = "ollama/ollama@sha256:" + "e" * 64
        with self.assertRaises(dp.ReleaseError):
            dp.verify_topology(doc, plan)

    def test_private_log_relay_requires_exact_read_only_directory(self) -> None:
        profile = self.target("nvidia-single")
        pins = manifest()
        plan = dp.resolve(self.root, profile, pins)
        doc = self.render(profile, pins)
        gateway = doc["services"]["gateway"]
        directory = self.root / ".service-logs"
        directory.mkdir(mode=0o700)
        mount = {
            "type": "bind",
            "source": str(directory),
            "target": "/host/root/service-logs",
            "read_only": True,
        }
        gateway["volumes"].append(mount)
        with self.assertRaises(dp.ReleaseError):
            dp.verify_topology(doc, plan, root=self.root)
        gateway["environment"]["HOST_LOG_RELAY_DIR"] = "service-logs"
        dp.verify_topology(doc, plan, root=self.root)
        for invalid in (
            {"source": "/var/run/docker.sock"},
            {"read_only": False},
            {"target": "/host/root"},
        ):
            with patch.dict(mount, invalid), self.assertRaises(dp.ReleaseError):
                dp.verify_topology(doc, plan, root=self.root)
        (directory / "unexpected").touch()
        with self.assertRaises(dp.ReleaseError):
            dp.verify_topology(doc, plan, root=self.root)

    def test_gb10_can_add_vllm_vision_and_speech(self) -> None:
        profile = self.target("nvidia-single", vision_engine="vllm", speech=True)
        pins = manifest()
        plan = dp.resolve(self.root, profile, pins)
        self.assertEqual(
            plan.layers, ["prod", "inference", "gpu", "vision-vllm", "speech"]
        )
        self.assertEqual(
            set(plan.images) - release.REQUIRED, {"vllm-vlm", "tts-service"}
        )
        self.assertEqual(plan.images["tts-service"], pins["TTS_IMAGE"])
        self.assertEqual(plan.gpu, {"ollama": 1, "vlm-service": 1, "vllm-vlm": 1})
        doc = self.render(profile, pins)
        services = doc["services"]
        self.assertEqual(services["vlm-service"]["environment"]["VLM_ENGINE"], "vllm")
        probes = services["gateway"]["environment"]["BABILUS_HEALTH_WORKERS"]
        self.assertEqual(
            set(probes.split(",")),
            {name for name in services if name.endswith("-service")},
        )
        # Speech receives neither site secrets nor a GPU.
        self.assertEqual(
            set(services["tts-service"]["environment"]), {"LOG_LEVEL", "TTS_MOCK"}
        )
        server = services["vllm-vlm"]
        model = json.loads(
            (release.ROOT / "deploy/vllm/vision-model.json").read_bytes()
        )["id"]
        self.assertIn(f"/models/{model}", server["command"])
        self.assertIn(f"--served-model-name={model}", server["command"])
        catalog = json.dumps(dp.site_models(self.root, profile.device))
        self.assertIn(model.replace("-8b", ":8b"), catalog)
        # The text server and the vision server run the same reviewed image.
        text = (release.ROOT / "deploy/compose/vllm.yaml").read_text()
        self.assertIn(dp.declared_vllm(self.root), text)

        for role, key, value in (
            ("vlm-service", "VLM_ENGINE", "ollama"),
            ("vlm-service", "VLLM_VLM_URL", "http://other:8001/v1"),
            ("vlm-service", "VLLM_VLM_MODEL", "other"),
            ("job-consumer", "VISION_CONCURRENCY", "1"),
        ):
            changed = copy.deepcopy(doc)
            changed["services"][role]["environment"][key] = value
            with self.subTest(key=key), self.assertRaises(dp.ReleaseError):
                release.verify_config(
                    json.dumps(changed), pins, native=False, plan=plan, root=self.root
                )
        broken: tuple[dict[str, Any], ...] = (
            {"ports": [{"target": 8001}]},
            {"volumes": []},
            {"image": "vllm/vllm-openai:latest"},
        )
        for change in broken:
            with (
                self.subTest(change=change),
                patch.dict(server, change),
                self.assertRaises(dp.ReleaseError),
            ):
                dp.verify_topology(doc, plan, root=self.root)

        for name, changes in (
            ("nvidia-single", {"vision_engine": "auto"}),
            ("nvidia-single", {"speech": "yes"}),
            ("nvidia-single", {"offline": True, "speech": True}),
            ("cpu-cloud", {"vision_engine": "vllm"}),
            ("cpu-cloud", {"speech": True}),
        ):
            with self.subTest(changes=changes), self.assertRaises(dp.ReleaseError):
                self.target(name, **changes)
        (self.root / "portable.json").touch()
        with self.assertRaisesRegex(dp.ReleaseError, "Portable"):
            dp.resolve(self.root, profile, pins)

    def test_web_console_is_optional_and_receives_no_secrets(self) -> None:
        keys = "CONSOLE_ORIGIN=https://console.example.test\n"
        secret = self.root / ".console-keys.env"
        pins = manifest()
        for name in ("nvidia-single", *dp.CPU):
            if name != "cpu-remote":
                self.assertNotIn("console", self.target(name).roles)
            profile = self.target(name, web_console_port=13091)
            plan = dp.resolve(self.root, profile, pins)
            self.assertEqual(plan.layers[-1], "web-console")
            self.assertEqual(plan.images["console"], pins["CONSOLE_IMAGE"])
            self.assertIn(
                "CONSOLE_SECRET_KEYS", plan.summary("a" * 40)["required_keys"]
            )
            # Without its origin and key the gateway keeps the listener closed.
            secret.unlink(missing_ok=True)
            with self.assertRaisesRegex(dp.ReleaseError, "CONSOLE_ORIGIN"):
                self.render(profile, pins, add_keys=False)
            secret.write_text(keys + 'CONSOLE_SECRET_KEYS={"v1":"synthetic"}\n')
            doc = self.render(profile, pins)
            console = doc["services"]["console"]
            self.assertFalse(console.get("environment"))
            self.assertFalse(console.get("volumes"))
            self.assertTrue(console["read_only"])
            self.assertEqual(console["ports"][0]["host_ip"], "127.0.0.1")
            self.assertEqual(console["ports"][0]["published"], "13091")
            console["environment"] = {"CONSOLE_SECRET_KEYS": "synthetic"}
            with self.assertRaisesRegex(dp.ReleaseError, "exposed"):
                release.verify_config(
                    json.dumps(doc), pins, native=False, plan=plan, root=self.root
                )
        for changes in (
            {"web_console_port": 3080},
            {"web_console_port": "3091"},
            {"web_console_port": 0},
            {"console_port": 3091, "web_console_port": 3091},
            {"web_console_port": None},
        ):
            with self.subTest(changes=changes), self.assertRaises(dp.ReleaseError):
                self.target(**changes)
        profile = self.target(web_console_port=3091, console_port=3090)
        self.assertEqual(profile.ports["console"], (3091, 3091))
        self.assertNotIn("ops-console", profile.required)
        (self.root / "portable.json").touch()
        self.assertIn("console", dp.resolve(self.root, profile, pins).images)
        self.assertEqual(
            self.target(offline=True, console_port=19091).ports["console"],
            (19091, 3091),
        )

    def test_rejects_unknown_ambiguous_or_unimplemented_profiles(self) -> None:
        for changes in (
            {"profile": "demo"},
            {"profile": "nvidia-multi"},
            {"profile": "other"},
            {"device_profile": "h100-80gb"},
            {"device_profile": "dgx-spark-gb10"},
            {"platform": "windows/amd64"},
            {"platform": "linux/386"},
            {"access": "public"},
            {"offline": "true"},
            {"offline": 0},
            {"offline": True, "weights_sha256": "a" * 64},
            {"version": True},
            {"gateway_port": 0},
            {"gateway_port": None},
            {"gateway_port": True},
            {"console_port": 65536},
            {"console_port": 3080},
            {"console_port": "3090"},
            {"PLATFORM_ADMIN_KEY": "private-value"},
        ):
            with self.subTest(changes=changes), self.assertRaises(dp.ReleaseError):
                self.target(**changes)
        for changes in (
            {"platform": "linux/amd64"},
            {"device_profile": "h100-80gb"},
            {"offline": True},
            {"offline": True, "weights_sha256": "invalid"},
        ):
            with self.assertRaises(dp.ReleaseError):
                self.target("nvidia-single", **changes)
        for raw in ("{}", '{"profile":"cpu-cloud","profile":"nvidia-single"}'):
            self.profile.write_text(raw)
            with self.assertRaises(dp.ReleaseError):
                dp.read_profile(self.profile)

    def test_existing_catalog_wins_and_incompatible_hardware_stops_the_plan(
        self,
    ) -> None:
        path = self.root / "config/device-profiles.yaml"
        original = (self.root / self.catalog).read_text()
        for key, value in (
            ("count: 1", "count: 4"),
            ("memory_gb: 128", "memory_gb: 24"),
            ("[arm64, aarch64]", "[amd64]"),
            ("vendor: nvidia", "vendor: none"),
            ("serving: ollama", "serving: vllm"),
        ):
            path.write_text(original.replace(key, value, 1))
            with self.subTest(key=key), self.assertRaises(dp.ReleaseError):
                dp.resolve(self.root, dp.LEGACY, {})
        path.write_text("profiles: [")
        with self.assertRaises(dp.ReleaseError):
            dp.resolve(self.root, self.target(), {})

    def test_local_models_come_from_the_device_profile_and_registry(self) -> None:
        models = dp.site_models(self.root, dp.DGX)
        self.assertEqual(list(models), ["qwen3:30b-a3b", "qwen3-vl:8b-instruct"])
        self.assertEqual(set(models.values()), {"apache-2.0"})
        catalog = self.root / self.catalog
        original = catalog.read_text()
        catalog.write_text(original.replace("llm: qwen3-30b-a3b", "llm: qwen3-32b"))
        plan = dp.resolve(self.root, dp.LEGACY, {})
        self.assertEqual(plan.model, "qwen3:32b")
        self.assertEqual(plan.vision_model, "qwen3-vl:8b-instruct")
        for model in ("missing", "qwen3-vl-8b", "turkish-gemma-9b-t1"):
            catalog.write_text(original.replace("llm: qwen3-30b-a3b", f"llm: {model}"))
            with self.subTest(model=model), self.assertRaises(dp.ReleaseError):
                dp.resolve(self.root, dp.LEGACY, {})
        catalog.write_text(original)
        registry = self.registry.read_text()
        for tag in ("../escape:1b", "library/x:1b", "no-tag", "7"):
            self.registry.write_text(registry.replace("qwen3:30b-a3b", tag))
            with self.subTest(tag=tag), self.assertRaises(dp.ReleaseError):
                dp.resolve(self.root, dp.LEGACY, {})

    def test_rejects_exposure_digest_and_device_drift(self) -> None:
        profile = self.target()
        pins = manifest()
        doc = self.render(profile, pins)
        plan = dp.resolve(self.root, profile, pins)
        services = doc["services"]
        port = services["gateway"]["ports"][0]
        for role, change in [
            ("gateway", {"ports": [port, port]}),
            ("gateway", {"ports": [{**port, "host_ip": "0.0.0.0"}]}),
            ("gateway", {"ports": [{**port, "published": "3091"}]}),
            ("valkey", {"ports": [port]}),
            ("valkey", {"network_mode": "host"}),
            ("gateway", {"platform": "linux/arm64"}),
            ("gateway", {"volumes": []}),
            (
                "job-consumer",
                {
                    "volumes": [
                        {
                            "type": "bind",
                            "source": "/dev",
                            "target": "/app/config",
                            "read_only": True,
                        }
                    ]
                },
            ),
            (
                "job-consumer",
                {
                    "volumes": [
                        {
                            "type": "bind",
                            "source": "/tmp/other",
                            "target": "/app/config",
                            "read_only": True,
                        }
                    ]
                },
            ),
            ("postgres", {"image": pins["VALKEY_IMAGE"]}),
            ("job-consumer", {"privileged": True}),
            ("job-consumer", {"runtime": "nvidia"}),
            ("job-consumer", {"devices": ["/dev/nvidia0"]}),
            ("job-consumer", {"gpus": [{"count": 1}]}),
            (
                "job-consumer",
                {
                    "deploy": {
                        "resources": {"reservations": {"devices": [{"count": 1}]}}
                    }
                },
            ),
        ]:
            with (
                self.subTest(role=role, change=change),
                patch.dict(services[role], change),
                self.assertRaises(dp.ReleaseError),
            ):
                dp.verify_topology(doc, plan, root=self.root)
        for extra in (True, False):
            bad = copy.deepcopy(doc)
            if extra:
                bad["services"]["ollama"] = {}
            else:
                del bad["services"]["job-consumer"]
            with self.assertRaises(dp.ReleaseError):
                dp.verify_topology(bad, plan)

    def test_remote_requires_identical_bindings_and_verification_before_pull(
        self,
    ) -> None:
        profile = self.target("cpu-remote")
        pins = manifest()
        plan = dp.resolve(self.root, profile, pins)
        doc = self.render(profile, pins)
        for role in ("job-consumer", "valkey"):
            changed = copy.deepcopy(doc)
            changed["services"][role].setdefault("environment", {})[
                "BABILUS_REMOTE_TOKEN"
            ] = "different-fixture-value"
            with self.assertRaises(dp.ReleaseError):
                release.verify_config(
                    json.dumps(changed), pins, native=False, plan=plan, root=self.root
                )
        for mode in ("up", "verify-running"):
            with (
                patch.object(dp, "host_platform", return_value=profile.platform),
                patch("subprocess.run", wraps=subprocess.run) as run,
                patch(
                    "babilus_shared.remote.Remote.probe",
                    side_effect=OSError("private-marker"),
                ) as probe,
                self.assertRaisesRegex(dp.ReleaseError, "TLS or model") as failed,
            ):
                release.deploy(self.root, pins, mode=mode, profile=profile)
            probe.assert_called_once()
            self.assertNotIn("private-marker", str(failed.exception))
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args.args[0][-3:], ["config", "--format", "json"])

    def test_cpu_start_and_verify_select_only_planned_roles(self) -> None:
        real_run = subprocess.run
        for platform in dp.PLATFORMS:
            for console in (None, 19090):
                profile = self.target(
                    platform=platform, console_port=console, gateway_port=18080
                )
                self.settings(profile.device, console=console is not None)
                all_pins = manifest()
                pins = {dp.variable(r): all_pins[dp.variable(r)] for r in profile.roles}
                pins["SOURCE_COMMIT"] = all_pins["SOURCE_COMMIT"]
                commands: list[list[str]] = []

                def compose(
                    args: list[str],
                    *,
                    calls: list[list[str]] = commands,
                    required: set[str] = profile.required,
                    **kwargs: Any,
                ) -> subprocess.CompletedProcess[str]:
                    if "config" in args:
                        return real_run(args, **kwargs)
                    calls.append(args)
                    if args[-3:] == ["ps", "--all", "--services"] and not self.started:
                        # Compose can print a single newline for an empty project.
                        return subprocess.CompletedProcess(args, 0, stdout="\n")
                    return subprocess.CompletedProcess(
                        args, 0, stdout="\n".join(required)
                    )

                with (
                    patch.object(dp, "host_platform", return_value=platform),
                    patch("subprocess.run", side_effect=compose),
                    patch.object(release, "wait_ready") as ready,
                    patch.object(release, "check_instances"),
                    patch("builtins.print"),
                ):
                    self.started = False
                    release.deploy(self.root, pins, mode="up", profile=profile)
                    self.started = True
                    ready.assert_called_once_with(18080, cpu=True)
                    pulled = next(cmd for cmd in commands if "pull" in cmd)
                    self.assertEqual(
                        pulled[pulled.index("pull") + 1 :], sorted(profile.required)
                    )
                    self.assertTrue(
                        any("up" in cmd and "--wait-timeout" in cmd for cmd in commands)
                    )
                    self.assertFalse(
                        any("ollama" in cmd or "--probe" in cmd for cmd in commands)
                    )
                    commands.clear()
                    release.deploy(
                        self.root, pins, mode="verify-running", profile=profile
                    )
                    self.assertFalse(
                        any("up" in cmd or "pull" in cmd for cmd in commands)
                    )
                    self.assertEqual(sum("--ready" in cmd for cmd in commands), 2)

    def test_cpu_rejects_unexpected_service_before_pull(self) -> None:
        profile = self.target(platform=dp.host_platform())
        self.settings(profile.device)
        real_run = subprocess.run

        def compose(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            if "config" in args:
                return real_run(args, **kwargs)
            self.assertEqual(args[-3:], ["ps", "--all", "--services"])
            return subprocess.CompletedProcess(args, 0, stdout="\ngateway\nollama\n")

        with (
            patch("subprocess.run", side_effect=compose),
            self.assertRaisesRegex(dp.ReleaseError, "Unexpected services"),
        ):
            release.deploy(self.root, manifest(), mode="up", profile=profile)

    def test_cpu_checks_consumer_health_and_optional_console_pin(self) -> None:
        pins = manifest()
        roles = self.target(console_port=19090).required
        ids = "\n".join(c * 64 for c in "abcde")
        rows = "\n".join(f"{role} {pins[dp.variable(role)]} healthy" for role in roles)
        for output in (
            rows,
            rows.replace("babilus-console@", "other-console@"),
            rows.replace(
                pins["CONSOLE_IMAGE"] + " healthy", pins["CONSOLE_IMAGE"] + " none"
            ),
            rows.replace(
                pins["JOB_CONSUMER_IMAGE"] + " healthy",
                pins["JOB_CONSUMER_IMAGE"] + " unhealthy",
            ),
        ):
            with patch(
                "subprocess.run",
                side_effect=[
                    subprocess.CompletedProcess([], 0, stdout=value)
                    for value in (ids, output)
                ],
            ):
                if output == rows:
                    release.check_instances([], self.root, {}, pins, cpu_services=roles)
                else:
                    with self.assertRaises(dp.ReleaseError):
                        release.check_instances(
                            [], self.root, {}, pins, cpu_services=roles
                        )

    def test_cpu_readiness_requires_matching_device_and_healthy_stores(self) -> None:
        report = {
            "ready": True,
            "device_profile": "vps-cpu",
            "maintenance_mode": False,
            "gpu": {"available": False, "mock": False, "count": 0},
            "dependencies": {"redis": "ok", "postgres": "ok"},
        }
        change: dict[str, Any]
        for change in (
            {"device_profile": dp.DGX},
            {"gpu": {"available": True}},
            {"maintenance_mode": True},
            {"dependencies": {}},
            {},
        ):
            reply = io.BytesIO(json.dumps({**report, **change}).encode())
            with patch("urllib.request.urlopen", return_value=reply):
                if change:
                    with self.assertRaises(dp.ReleaseError):
                        release.wait_ready(cpu=True)
                else:
                    release.wait_ready(cpu=True)

    def test_cpu_rejects_mock_engines_and_unavailable_operations(self) -> None:
        profile = self.target()
        for key in ("LLM_MOCK", "VLM_MOCK", "EMBED_MOCK"):
            self.settings(profile.device, f"{key}=true")
            with self.assertRaisesRegex(dp.ReleaseError, "real external routing"):
                release.deploy(self.root, manifest(), mode="check", profile=profile)
        with patch("subprocess.run") as run:
            for mode in ("stage", "rollback", "compose"):
                with self.assertRaises(dp.ReleaseError):
                    release.deploy(self.root, manifest(), mode=mode, profile=profile)
            run.assert_not_called()

    def test_unsupported_targets_stop_before_any_docker_command(self) -> None:
        pins = manifest()
        with patch("subprocess.run") as run:
            for mode in ("stage", "rollback", "compose"):
                with self.assertRaises(dp.ReleaseError):
                    release.deploy(
                        self.root, pins, mode=mode, profile=self.target("cpu-remote")
                    )
            with (
                patch.object(dp, "host_platform", return_value="linux/amd64"),
                self.assertRaises(dp.ReleaseError),
            ):
                release.deploy(self.root, pins, mode="up")
            run.assert_not_called()

    def test_conflicts_stop_before_pull_or_start(self) -> None:
        for device, extra in (
            ("vps-cpu", ""),
            (dp.DGX, "GATEWAY_BIND_HOST=0.0.0.0"),
            (dp.DGX, "NVIDIA_GPU_COUNT=2"),
        ):
            self.settings(device, extra)
            with (
                patch.object(dp, "host_platform", return_value="linux/arm64"),
                patch("subprocess.run", wraps=subprocess.run) as run,
                self.assertRaises(dp.ReleaseError),
            ):
                release.deploy(self.root, manifest(), mode="up")
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args.args[0][-3:], ["config", "--format", "json"])
