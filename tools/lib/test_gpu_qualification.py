"""NVIDIA candidates. Use real Compose config and synthetic runtime observations."""

import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

import jsonschema  # type: ignore[import-untyped]

from tools.lib import deployment as dp
from tools.lib import gpu_qualification as gpu
from tools.lib import release
from tools.lib.test_rust_compose import manifest

IDS = [f"GPU-00000000-0000-0000-0000-{n:012d}" for n in range(4)]
MULTI = "h100-80gb-x4"
PROFILES = release.ROOT / "deploy/profiles"


class QualificationTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plan = dp.resolve(
            release.ROOT, dp.qualification_profile(MULTI), manifest()
        )

    def test_every_candidate_is_exclusive_and_cannot_start_a_site(self) -> None:
        for name, spec in dp.CANDIDATES.items():
            with self.subTest(name=name):
                profile = dp.qualification_profile(name)
                plan = dp.resolve(release.ROOT, profile, manifest())
                self.assertEqual(plan.gpu, {"ollama": spec.count})
                self.assertEqual(
                    plan.model,
                    "qwen3:32b"
                    if name in ("h100-80gb", "a100-80gb")
                    else "qwen3:30b-a3b",
                )
                self.assertEqual(profile.required, {"llm-service", "ollama"})
                self.assertEqual(plan.summary(None)["support"], "qualification-only")
                self.assertFalse(profile.ports)
                with patch("builtins.print"):
                    release.deploy(
                        release.ROOT, manifest(), mode="check", profile=profile
                    )
                with patch("subprocess.run") as run:
                    for action in (
                        "up",
                        "native-smoke",
                        "compose",
                        "stage",
                        "rollback",
                        "verify-running",
                    ):
                        with self.assertRaises(dp.ReleaseError):
                            release.deploy(
                                release.ROOT, manifest(), mode=action, profile=profile
                            )
                    run.assert_not_called()

    def test_schema_and_reader_reject_ambiguous_combinations(self) -> None:
        validator = jsonschema.Draft202012Validator(
            json.loads((PROFILES / "schema.json").read_bytes())
        )
        path = self.root / "profile.json"
        for file in ("nvidia-workstation", "nvidia-rented", "nvidia-multi"):
            doc = json.loads((PROFILES / f"{file}.json").read_bytes())
            validator.validate(doc)
            self.assertEqual(
                dp.read_profile(PROFILES / f"{file}.json"),
                dp.qualification_profile(doc["device_profile"]),
            )
            for change in (
                {"platform": "linux/arm64"},
                {"purpose": "release"},
                {"console_port": None},
                {"gateway_port": 3080},
                {"device_profile": "dgx-spark-gb10"},
                {
                    "profile": "nvidia-single"
                    if file == "nvidia-multi"
                    else "nvidia-multi"
                },
            ):
                invalid = {**doc, **change}
                self.assertFalse(validator.is_valid(invalid))
                path.write_text(json.dumps(invalid))
                with self.assertRaises(dp.ReleaseError):
                    dp.read_profile(path)

    def test_dedicated_rented_cards_and_reserved_memory(self) -> None:
        for model, mib in (("L40S", 46068), ("A10", 23028)):
            spec = next(s for s in dp.CANDIDATES.values() if s.product == model)
            row = f"{IDS[0]}, NVIDIA {model}, {mib}, 570.1, [N/A]"
            self.assertEqual(gpu.inventory(spec, row), (IDS[:1], "570.1", [mib]))
            with self.assertRaises(dp.ReleaseError):
                gpu.inventory(spec, row.replace(model, model + "G"))

    def test_placement_needs_the_engine_on_every_device(self) -> None:
        rows = [f"{id_}, NVIDIA H100 80GB HBM3, 81559, 570.1, Disabled" for id_ in IDS]
        spec = dp.CANDIDATES[MULTI]
        self.assertEqual(
            gpu.inventory(spec, "\n".join(rows)), (IDS, "570.1", [81559] * 4)
        )
        for wrong in (
            rows[:1],
            rows[:1] * 4,
            [rows[0].replace("81559", "40000"), *rows[1:]],
            [rows[0].replace("570.1", "570.2"), *rows[1:]],
            [rows[0].replace("H100", "A100"), *rows[1:]],
            [rows[0].replace("Disabled", "Enabled"), *rows[1:]],
        ):
            with self.assertRaises(dp.ReleaseError):
                gpu.inventory(spec, "\n".join(wrong))
        allocations = [f"{id_}, 34, 4000" for id_ in IDS]
        self.assertEqual(
            gpu.placement(IDS, "PID\n34", "\n".join(allocations)), [4000] * 4
        )
        for bad in (
            allocations[:-1],
            allocations + [f"{IDS[0]}, 35, 80"],
            [f"{IDS[0]}, 34, 0", *allocations[1:]],
        ):
            with self.assertRaises(dp.ReleaseError):
                gpu.placement(IDS, "PID\n34", "\n".join(bad))

    def test_rejects_drift_in_rendered_reservations_and_mounts(self) -> None:
        session = gpu.Session(self.root, self.plan, IDS, self.root / "models")
        doc = json.loads(session.compose("config", "--format", "json"))
        gpu.validate(doc, session.spec)
        for field, value in (
            ("count", 4),
            ("device_ids", IDS[:1]),
            ("device_ids", IDS[::-1]),
        ):
            other = copy.deepcopy(doc)
            reservation = other["services"]["ollama"]["deploy"]["resources"][
                "reservations"
            ]["devices"][0]
            reservation[field] = value
            with self.assertRaises(dp.ReleaseError):
                gpu.validate(other, session.spec)
        for key, override in (
            ("privileged", True),
            ("ports", [{"target": 11434}]),
            ("volumes", []),
            ("environment", {"OLLAMA_HOST": "other"}),
        ):
            changed = copy.deepcopy(doc)
            changed["services"]["ollama"][key] = override
            with self.assertRaises(dp.ReleaseError):
                gpu.validate(changed, session.spec)

    def test_verified_manifest_also_requires_intact_weight_blobs(self) -> None:
        path = self.root / "manifests/registry.ollama.ai/library/qwen3"
        path.mkdir(parents=True)
        (self.root / "blobs").mkdir()
        data = b"fixture"
        digest = hashlib.sha256(data).hexdigest()
        blob = self.root / "blobs" / ("sha256-" + digest)
        blob.write_bytes(data)
        entry = {"size": len(data), "digest": "sha256:" + digest}
        raw = json.dumps({"config": entry, "layers": [entry]}).encode()
        (path / "32b").write_bytes(raw)
        expected = hashlib.sha256(raw).hexdigest()
        gpu.verify_store(self.root, "qwen3:32b", expected)
        with self.assertRaises(dp.ReleaseError):
            gpu.verify_store(self.root, "qwen3:32b", "0" * 64)
        blob.write_bytes(b"changed")
        with self.assertRaises(dp.ReleaseError):
            gpu.verify_store(self.root, "qwen3:32b", expected)

    def test_idle_gpu_cannot_pass_on_memory_alone(self) -> None:
        session = gpu.Session(self.root, self.plan, IDS, self.root / "models")
        rows = "\n".join(f"{identifier}, {n}" for n, identifier in enumerate(IDS))
        with (
            patch.object(session, "command", return_value=rows),
            self.assertRaisesRegex(dp.ReleaseError, "No measured load"),
        ):
            session.load(IDS, ("docker", "exec"), "probe")

    def test_restart_redaction_and_failure_cleanup(self) -> None:
        session = gpu.Session(self.root, self.plan, IDS, self.root / "models")
        real = session.command
        phases: list[str] = []
        commands = []
        fail = False

        def run(*args: str, **kwargs: Any) -> str:
            if "config" in args:
                return real(*args, **kwargs)
            commands.append(args)
            if "--query-gpu=uuid,utilization.gpu" in args:
                return "\n".join(f"{identifier}, 80" for identifier in reversed(IDS))
            if args[0] == "nvidia-smi":
                return "\n".join(f"{id_}, 42, 1024" for id_ in IDS) if phases else ""
            if "ps" in args:
                return "a" * 64
            if "inspect" in args:
                return "new" if any("restart" in c for c in commands) else "old"
            if "top" in args:
                return "PID\n42"
            if "nvidia-smi" in args:
                return "\n".join(IDS)
            if "python" in args:
                phase = args[args.index("-") + 1]
                phases.append(phase)
                self.assertEqual(kwargs["source"], "signed code")
                if fail:
                    return '{"vram_bytes":1}'
                data = (
                    {
                        "parallel_tokens": 9,
                        "overlap_ns": 1,
                        "parallel_ms": 20,
                        "after_disconnect_ms": 3,
                    }
                    if phase == "load"
                    else {"inference_ms": 1}
                )
                return json.dumps({"vram_bytes": 1000, **data})
            return ""

        with patch.object(session, "command", side_effect=run):
            report = session.run(self.plan, IDS, "signed code", "a" * 64, "Q4_K_M")
            self.assertEqual(phases, ["warmup", "load", "restart"])
            self.assertEqual(report["load"]["gpu_peak_utilization_percent"], [80] * 4)
            self.assertTrue(any("restart" in args for args in commands))
            self.assertIn("down", commands[-1])
            self.assertNotIn(IDS[0], json.dumps(report))
            phases.clear()
            commands.clear()
            fail = True
            with self.assertRaises(dp.ReleaseError):
                session.run(self.plan, IDS, "signed code", "a" * 64, "Q4_K_M")
            self.assertIn("down", commands[-1])
