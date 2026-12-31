"""Exercise release inventory without a Docker socket, a database or a GPU."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.diagnostics import release_inventory as inv
from tools.lib import release
from tools.lib.test_rust_compose import manifest


class ReleaseInventoryTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        shutil.copytree(
            release.ROOT / "database/migrations", self.root / "database/migrations"
        )
        layer = Path("deploy/compose/inference.yaml")
        (self.root / layer.parent).mkdir(parents=True)
        shutil.copyfile(release.ROOT / layer, self.root / layer)
        self.file = self.root / "release.env"

    def write(self) -> dict[str, str]:
        pins = manifest()
        (self.root / ".release-source").write_text(pins["SOURCE_COMMIT"])
        self.file.write_text("".join(f"{k}={v}\n" for k, v in pins.items()))
        return pins

    def test_offline_defaults_are_not_live_evidence(self) -> None:
        (self.root / ".env").write_text("PLATFORM_ADMIN_KEY=PRIVATE_VALUE")
        with patch("subprocess.run") as run:
            report = inv.inventory(self.root, None, None)
        run.assert_not_called()
        self.assertNotIn("PRIVATE_VALUE", json.dumps(report))
        self.assertIn("not_observed", inv.table(report))
        self.assertEqual(report["plan"], "repository_defaults")
        self.assertEqual(report["production_approval"], "not_assessed")
        for name in (
            "observed_at",
            "source_commit",
            "manifest_commit",
            "nvidia",
            "architecture",
        ):
            self.assertIsNone(report[name])
        self.assertIsNone(report["schema"]["matches"])
        rows = report["roles"]
        self.assertTrue(all(row["observed"] is None for row in rows))
        self.assertEqual(
            {r["service"] for r in rows if r["required"]}, release.REQUIRED
        )
        self.assertCountEqual([r["role"] for r in rows], [*release.ROLES, "ollama"])
        engine = next(r for r in rows if r["role"] == "ollama")
        self.assertRegex(engine["planned_image"], rf"^ollama/ollama@{release.DIGEST}$")

    def test_cpu_inventory_does_not_require_local_workers_or_ollama(self) -> None:
        self.write()
        shutil.copytree(release.ROOT / "config/devices", self.root / "config/devices")
        (self.root / "deploy/compose/inference.yaml").unlink()
        for name, size in (("cpu-cloud", 4), ("cpu-remote", 5)):
            report = inv.inventory(
                self.root,
                self.file,
                None,
                profile_file=release.ROOT / f"deploy/profiles/{name}.json",
            )
            self.assertEqual(report["deployment_profile"], name)
            self.assertEqual(report["profiles"], [])
            self.assertEqual(
                report["layers"],
                ["control", "web-console"] if size == 5 else ["control"],
            )
            self.assertEqual(sum(r["required"] for r in report["roles"]), size)
            for row in report["roles"]:
                self.assertEqual(row["required"], row["planned_image"] is not None)

    def test_pinned_rust_roles_need_no_extra_layers(self) -> None:
        pins = self.write()
        report = inv.inventory(self.root, self.file, None)
        rows = {r["role"]: r for r in report["roles"]}
        self.assertEqual(report["layers"], ["prod", "inference", "gpu"])
        for name in release.ROLES:
            self.assertEqual(rows[name]["planned_image"], pins[release.variable(name)])
        for name in release.RUST:
            self.assertEqual(rows[name]["planned_runtime"], "rust")
            self.assertIsNone(rows[name]["observed"])

    def test_observe_babilus_rust_image(self) -> None:
        image = release.REGISTRY + "-rust-gateway@sha256:" + "e" * 64
        instance = inv.Instance("f" * 64, "running", image, None)
        result = inv.observed_role("gateway", image, None, [instance])
        self.assertEqual(result["runtime"], "rust")
        self.assertEqual(result["status"], "image_match")

    def test_old_manifest_does_not_inherit_new_store_images(self) -> None:
        pins = self.write()
        self.file.write_text(
            "".join(
                f"{key}={value}\n"
                for key, value in pins.items()
                if key not in {"VALKEY_IMAGE", "POSTGRES_IMAGE"}
            )
        )
        report = inv.inventory(self.root, self.file, None)
        self.assertEqual(report["plan"], "legacy_manifest")
        for row in report["roles"]:
            if row["role"] in release.STORES:
                self.assertIsNone(row["planned_image"])
        with self.assertRaises(release.ReleaseError):
            release.release(self.root, self.file)

    def test_invalid_source_and_manifest_stop_before_observation(self) -> None:
        self.write()
        marker = self.root / ".release-source"
        with patch.object(inv, "containers") as inspect:
            for invalid in ("secret-value", "b" * 40):
                marker.write_text(invalid)
                with self.assertRaises(release.ReleaseError):
                    inv.inventory(self.root, self.file, "demo")
            marker.write_text("a" * 40)
            self.file.write_text(self.file.read_text().replace("@sha256:", ":mutable-"))
            with self.assertRaises(release.ReleaseError):
                inv.inventory(self.root, self.file, "demo")
        inspect.assert_not_called()

    def test_observation_requires_an_explicit_valid_project(self) -> None:
        with patch.object(inv, "query") as query:
            for project in ("", " ", "-invalid", "project/other"):
                with (
                    self.subTest(project=project),
                    self.assertRaises(release.ReleaseError),
                ):
                    inv.inventory(self.root, None, project)
        query.assert_not_called()

    def test_labeled_inspection_redacts_untrusted_values_and_handles_null(self) -> None:
        pins = self.write()
        ids = ["1" * 64, "2" * 64]
        rows = [
            [ids[0], "gateway", "running", pins["GATEWAY_IMAGE"], None],
            [ids[1], "job-consumer", "running", "private.invalid/secret:tag", "secret"],
        ]
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(
                inv,
                "query",
                side_effect=[
                    "\n".join(ids),
                    "\n".join(map(json.dumps, rows)),
                    "NVIDIA GB10, 580.95.05",
                ],
            ) as run,
        ):
            report = inv.inventory(self.root, self.file, "demo")
        self.assertIn(
            "label=com.docker.compose.project=demo", run.call_args_list[0].args
        )
        self.assertIn(
            "label=com.docker.compose.oneoff=False", run.call_args_list[0].args
        )
        self.assertIn(inv.INSPECT, run.call_args_list[1].args)
        self.assertNotIn(".Env", inv.INSPECT)
        self.assertNotIn("secret", json.dumps(report))
        self.assertNotIn(ids[0], json.dumps(report))
        self.assertIn("NVIDIA GB10 (driver 580.95.05)", inv.table(report))
        roles = {r["role"]: r["observed"] for r in report["roles"]}
        self.assertEqual(roles["gateway"]["status"], "image_match")
        self.assertIsNone(roles["gateway"]["revision"])
        self.assertEqual(roles["job-consumer"]["status"], "image_mismatch")
        self.assertIsNone(roles["job-consumer"]["runtime"])
        self.assertEqual(roles["postgres"]["status"], "absent")
        self.assertIsNone(report["schema"]["matches"])

    def test_role_drift_and_stopped_or_ambiguous_stores(self) -> None:
        pins = self.write()
        pg = pins["POSTGRES_IMAGE"]
        running = inv.Instance("f" * 64, "running", pg, None)
        examples = [
            ([running, running], "multiple"),
            ([inv.Instance("1" * 64, "exited", pg, None)], "not_running"),
            ([inv.Instance("1" * 64, "running", pg, "b" * 40)], "revision_mismatch"),
            (
                [inv.Instance("1" * 64, "running", "postgres:local", None)],
                "image_mismatch",
            ),
        ]
        for items, status in examples:
            with (
                self.subTest(status=status),
                patch.object(inv, "containers", return_value={"postgres": items}),
                patch.object(inv, "gpus", return_value=None),
                patch.object(inv, "database_history") as read,
            ):
                report = inv.inventory(self.root, self.file, "demo")
                read.assert_not_called()
                row = next(r for r in report["roles"] if r["role"] == "postgres")
                self.assertEqual(row["observed"]["status"], status)
        other = inv.Instance(
            "1" * 64,
            "running",
            release.repository("job-consumer") + "@sha256:" + "b" * 64,
            None,
        )
        actual = inv.observed_role(
            "job-consumer", pins["JOB_CONSUMER_IMAGE"], "a" * 40, [other]
        )
        self.assertEqual(actual["runtime"], "rust")
        self.assertEqual(actual["status"], "image_mismatch")

    def test_full_history_and_not_only_latest_number_is_checked(self) -> None:
        pins = self.write()
        instance = inv.Instance("1" * 64, "running", pins["POSTGRES_IMAGE"], "a" * 40)
        expected = inv.migrations(self.root)
        for observed, match in [
            (expected, True),
            (expected[1:], False),
            (["changed", *expected[1:]], False),
            (None, None),
        ]:
            with (
                patch.object(inv, "containers", return_value={"postgres": [instance]}),
                patch.object(inv, "gpus", return_value=None),
                patch.object(inv, "database_history", return_value=observed) as read,
            ):
                report = inv.inventory(self.root, self.file, "demo")
                read.assert_called_once_with(instance.identifier)
                self.assertIs(report["schema"]["matches"], match)
                self.assertNotIn("changed", json.dumps(report))
                self.assertTrue(report["observed_at"])

    def test_only_local_bounded_probes_and_read_only_sql(self) -> None:
        with (
            patch.dict(
                os.environ, {"DOCKER_HOST": "tcp://private.invalid:2375"}, clear=True
            ),
            patch.object(inv, "query") as query,
        ):
            with self.assertRaises(release.ReleaseError):
                inv.containers("demo")
            query.assert_not_called()
        with patch.object(inv, "docker", return_value="") as run:
            self.assertEqual(inv.database_history("f" * 64), [])
            self.assertIn("BEGIN READ ONLY", run.call_args.args[-1])
            self.assertIn("public.schema_migrations", run.call_args.args[-1])
        with patch(
            "subprocess.run", side_effect=subprocess.TimeoutExpired("probe", 10)
        ) as probe:
            self.assertIsNone(inv.gpus())
            self.assertEqual(set(probe.call_args.kwargs["env"]), {"LC_ALL", "PATH"})
            self.assertIs(probe.call_args.kwargs["stderr"], subprocess.DEVNULL)

    def test_gpu_fields_are_allowlisted(self) -> None:
        with patch.object(inv, "query", return_value="NVIDIA GB10, 580.95.05"):
            self.assertEqual(
                inv.gpus(), [{"model": "NVIDIA GB10", "driver": "580.95.05"}]
            )
        for invalid in (
            "",
            "private, 123.4",
            "NVIDIA GB10, secret",
            "NVIDIA GB10, 580.95, private",
        ):
            with patch.object(inv, "query", return_value=invalid):
                self.assertIsNone(inv.gpus())
