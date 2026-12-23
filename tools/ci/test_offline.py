"""Synthetic OCI graphs, isolated model stores and the signed offline installer."""

import argparse
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from deploy.install import portable
from tools.ci.test_portable import PortableFixture
from tools.lib import deployment as dp
from tools.lib import image_archive, offline, release

LOCAL_MODELS = dp.site_models(release.ROOT, dp.DGX)


def graph(blobs: dict[str, bytes], role: str) -> str:
    """Multi-platform index, shared layers and platform-specific configs."""

    def blob(kind: str, data: bytes) -> dict[str, Any]:
        digest = "sha256:" + hashlib.sha256(data).hexdigest()
        blobs[digest] = data
        return {
            "mediaType": f"application/vnd.oci.image.{kind}",
            "digest": digest,
            "size": len(data),
        }

    def document(kind: str, **fields: Any) -> dict[str, Any]:
        media = f"application/vnd.oci.image.{kind}.v1+json"
        return blob(
            kind + ".v1+json",
            json.dumps(dict(schemaVersion=2, mediaType=media, **fields)).encode(),
        )

    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode="w") as layer:
        image_archive.put(layer, "test.json", {"synthetic": True})
    layer_desc = blob("layer.v1.tar", payload.getvalue())
    children = []
    for arch in ("arm64", "amd64"):
        platform = {"os": "linux", "architecture": arch}
        config = blob(
            "config.v1+json",
            json.dumps(
                {
                    **platform,
                    "config": {"Cmd": ["/test", role]},
                    "rootfs": {"type": "layers", "diff_ids": [layer_desc["digest"]]},
                }
            ).encode(),
        )
        child = document("manifest", config=config, layers=[layer_desc])
        children.append({**child, "platform": platform})
    return str(document("index", manifests=children)["digest"])


def archive(path: Path, blobs: dict[str, bytes]) -> None:
    with tarfile.open(path, "w") as source:
        image_archive.put(
            source, "index.json", {"untrusted": "evil.example/image:latest"}
        )
        image_archive.put(source, "../../outside", {})
        for digest, data in blobs.items():
            info = tarfile.TarInfo("blobs/" + digest.replace(":", "/"))
            info.size = len(data)
            source.addfile(info, io.BytesIO(data))


class ArchiveTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.raw = self.root / "raw.tar"
        self.blobs: dict[str, bytes] = {}
        self.images = {
            r: f"{release.REGISTRY}-{r}@{graph(self.blobs, r)}" for r in dp.CONTROL
        }
        self.metadata = {
            "profiles": {"cpu-cloud": list(dp.PLATFORMS)},
            "images": self.images,
            "source_commit": "a" * 40,
        }
        example = "deploy/profiles/cpu-cloud.json"
        self.files = {example: (release.ROOT / example).read_bytes()}
        self.args = argparse.Namespace(
            action="import-images",
            profile="cpu-cloud",
            console=None,
            platform=dp.host_platform(),
            archive=self.raw,
        )

    def test_docker_only_sees_clean_verified_native_graph(self) -> None:
        archive(self.raw, self.blobs)

        def docker(*args: str) -> str:
            if args[0] == "load":
                with tarfile.open(args[-1]) as snapshot:
                    self.assertNotIn("../../outside", snapshot.getnames())
                    self.assertEqual(
                        len(snapshot.getnames()), 2 + len(self.images) * 3 + 1
                    )
                    index = snapshot.extractfile("index.json")
                    assert index
                    roots = json.load(index)["manifests"]
                    self.assertEqual(
                        [r["annotations"]["io.containerd.image.name"] for r in roots],
                        list(self.images.values()),
                    )
                return ""
            self.assertEqual(args[0], "inspect")
            return "\n".join(
                f"{self.args.platform} {json.dumps([ref])}" for ref in args[3:]
            )

        with patch.object(offline, "docker", side_effect=docker) as run:
            offline.transfer(self.metadata, self.files, self.args)
            self.assertEqual(run.call_count, 2)

    def test_no_load_on_corruption_missing_blob_or_wrong_platform(self) -> None:
        layer = next(iter(self.blobs))
        with patch.object(offline, "docker") as run:
            for content in (b"x" * len(self.blobs[layer]), b"", None):
                bad = self.blobs.copy()
                if content is None:
                    bad.pop(layer)
                else:
                    bad[layer] = content
                archive(self.raw, bad)
                with self.assertRaises(dp.ReleaseError):
                    offline.transfer(self.metadata, self.files, self.args)
            archive(self.raw, self.blobs)
            self.args.platform = next(
                p for p in dp.PLATFORMS if p != dp.host_platform()
            )
            with self.assertRaises(dp.ReleaseError):
                offline.transfer(self.metadata, self.files, self.args)
            run.assert_not_called()

    def test_mirror_has_no_fallback_and_never_changes_signed_pins(self) -> None:
        self.args.action = "export-images"
        self.args.mirror = "registry.example:5443/team/babilus"

        def docker(*args: str) -> str:
            if args[0] == "save":
                archive(Path(args[2]), self.blobs)
            else:
                self.assertEqual(args[:3], ("pull", "--platform", self.args.platform))
                self.assertTrue(args[-1].startswith(self.args.mirror + "/babilus-"))
            return ""

        with patch.object(
            offline, "docker", side_effect=dp.ReleaseError("mirror unavailable")
        ) as run:
            with self.assertRaises(dp.ReleaseError):
                offline.transfer(self.metadata, self.files, self.args)
            self.assertEqual(run.call_count, 1)
            self.assertFalse(self.raw.exists())
        with patch.object(offline, "docker", side_effect=docker):
            report = offline.transfer(self.metadata, self.files, self.args)
            self.assertEqual(report["images"], self.images)
            image_archive.rebuild(
                self.raw,
                self.root / "check.tar",
                list(self.images.values()),
                self.args.platform,
            )
        for mirror in (
            "user:pass@registry.example/a",
            "registry.example/../x",
            "https://site/a",
            "short/name",
            "site.example:99999/a",
        ):
            with self.assertRaises(dp.ReleaseError):
                offline.source_ref("x", mirror)

    def test_daemon_and_cache_mismatch(self) -> None:
        pin = self.images["valkey"]
        for line in ("linux/amd64 []", f"linux/arm64 {json.dumps([pin])}"):
            with (
                patch.object(offline, "docker", return_value=line),
                self.assertRaises(dp.ReleaseError),
            ):
                offline.cached([pin], "linux/amd64")
        with (
            patch.dict(os.environ, DOCKER_HOST="tcp://example.invalid"),
            self.assertRaises(dp.ReleaseError),
        ):
            offline.docker("inspect", pin)


class OfflineSiteTests(PortableFixture):
    def test_signed_inventory_and_failed_install_have_no_site_side_effect(self) -> None:
        cmd = (sys.executable, "-I", self.package)
        for profile, expected in (
            ("cpu-cloud", 4),
            ("cpu-remote", 5),
            ("nvidia-single", 12),
        ):
            report = json.loads(
                self.invoke(
                    *cmd,
                    "offline-info",
                    "--profile",
                    profile,
                    "--platform",
                    "linux/arm64",
                )
            )
            self.assertEqual(len(report["images"]), expected)
            self.assertEqual(report["licenses"]["babilus"], "Apache-2.0")
            self.assertIn("valkey", report["licenses"])
            if profile == "nvidia-single":
                self.assertEqual(
                    {k: v["status"] for k, v in report["weights"].items()},
                    dict.fromkeys(LOCAL_MODELS, "missing"),
                )
            else:
                self.assertFalse(report["weights"])
        self.invoke(
            *cmd, "install", "--offline", "--profile", "cpu-cloud", self.site, fail=True
        )
        self.assertFalse(self.site.exists())

    def test_gb10_copies_only_approved_weights_and_checks_again(self) -> None:
        source = self.root / "approved"
        models = source / "models"
        blob = b"approved test data"
        digest = hashlib.sha256(blob).hexdigest()
        (models / "blobs").mkdir(parents=True)
        (models / "blobs" / ("sha256-" + digest)).write_bytes(blob)
        (models / "blobs" / "extra").write_bytes(b"unrelated")
        layer = {"digest": "sha256:" + digest, "size": len(blob)}
        raw = json.dumps({"config": layer, "layers": [layer]}).encode()
        pins = dict.fromkeys(LOCAL_MODELS, hashlib.sha256(raw).hexdigest())
        (source / "digests.json").write_text(json.dumps(pins))
        approved = hashlib.sha256((source / "digests.json").read_bytes()).hexdigest()
        with self.assertRaisesRegex(dp.ReleaseError, "unapproved"):
            offline.copy_weights(source, self.site, "0" * 64, LOCAL_MODELS)
        self.assertFalse(self.site.exists())
        for tag in pins:
            path = (models / "manifests/registry.ollama.ai/library").joinpath(
                *tag.split(":")
            )
            path.parent.mkdir(parents=True)
            path.write_bytes(raw)
        metadata, files = portable.read_package(self.package)
        self.site.mkdir()
        with (
            patch.object(dp, "host_platform", return_value="linux/arm64"),
            patch.object(offline, "cached") as cache,
        ):
            portable.prepare(
                self.site,
                metadata,
                files,
                "nvidia-single",
                disconnected=True,
                weights=source,
                weights_sha256=approved,
            )
            self.assertEqual(len(cache.call_args.args[0]), 12)
            root = (self.site / "current").resolve()
            profile = dp.read_profile(root / "deployment.json")
            self.assertTrue(profile.offline)
            self.assertFalse(profile.permits("compose"))
            self.assertFalse((self.site / "weights/models/blobs/extra").exists())
            retained = self.site / "weights/models/blobs" / ("sha256-" + digest)
            retained.write_bytes(b"x" * len(blob))
            with self.assertRaisesRegex(dp.ReleaseError, "invalid"):
                portable.prepare(self.site, metadata, files, None)
            retained.unlink()
            self.assertEqual(
                set(offline.weights(self.site / "weights", approved, pins)[0].values()),
                {"missing"},
            )

    def test_offline_start_restart_and_missing_cache(self) -> None:
        metadata, files = portable.read_package(self.package)
        self.site.mkdir()
        with patch.object(offline, "cached"):
            portable.prepare(self.site, metadata, files, "cpu-cloud", disconnected=True)
        root = (self.site / "current").resolve()
        profile = dp.read_profile(root / "deployment.json")
        pins = release.release(root, root / "release.env")
        real_run = subprocess.run
        calls: list[list[str]] = []

        def compose(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            if "config" in args:
                return real_run(args, **kwargs)
            calls.append(args)
            return subprocess.CompletedProcess(
                args, 0, stdout="\n".join(profile.required)
            )

        with (
            patch("subprocess.run", side_effect=compose),
            patch.object(offline, "cached") as cache,
            patch.object(release, "wait_ready"),
            patch.object(release, "check_instances"),
            patch("builtins.print"),
        ):
            cache.side_effect = dp.ReleaseError("missing")
            with self.assertRaises(dp.ReleaseError):
                release.deploy(root, pins, mode="up", profile=profile)
            self.assertFalse(calls)
            cache.side_effect = None
            for _ in range(2):
                release.deploy(root, pins, mode="up", profile=profile)
            self.assertFalse(any("pull" in call for call in calls))
            commands = [cmd for cmd in calls if "up" in cmd or "run" in cmd]
            self.assertEqual(len(commands), 8)
            self.assertEqual(
                [cmd[-2] for cmd in commands if cmd[-1] == "--check"],
                ["gateway", "job-consumer"] * 2,
            )
            for cmd in commands:
                self.assertEqual(cmd[cmd.index("--pull") + 1], "never")
