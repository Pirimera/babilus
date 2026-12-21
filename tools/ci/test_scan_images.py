"""Exercise the release gate with a real jq parser and simulated tool exits."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCANNER = Path(__file__).with_name("scan-images.sh").resolve()


class ImageScanTests(unittest.TestCase):
    def scan(
        self,
        *architectures: str,
        fail: str = "",
        batch: bool = False,
        drift: bool = False,
    ) -> tuple[int, list[str]]:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "oci-layout").touch()
            manifests = [
                {
                    "platform": {"architecture": arch, "os": "linux"},
                    "digest": f"sha256:{i:064x}",
                }
                for i, arch in enumerate(architectures)
            ]
            manifests.append(
                {
                    "platform": {"architecture": "unknown", "os": "unknown"},
                    "annotations": {
                        "vnd.docker.reference.type": "attestation-manifest"
                    },
                }
            )
            (root / "index.json").write_text(json.dumps({"manifests": manifests}))
            (root / "scans").touch()
            skopeo = root / "skopeo"
            skopeo.write_text(
                """#!/bin/sh
case "$*" in
    "inspect --raw "*) cat "$TEST_DIR/index.json" ;;
    "inspect --format "*) echo "linux/$(basename "$4" .tar)" ;;
    "--override-os linux --override-arch "*) exit 0 ;;
    *) exit 2 ;;
esac
"""
            )
            docker = root / "docker"
            docker.write_text(
                """#!/bin/sh
case "$*" in
    *--download-db-only*) exit 0 ;;
    *"--network none"*"--severity HIGH,CRITICAL --exit-code 1"*"--input /scan/"*)
        for arg do last=$arg; done
        arch=$(basename "$last" .tar)
        echo "$arch" >> "$TEST_DIR/scans"
        test "$arch" != "$FAIL"
        ;;
    *) exit 2 ;;
esac
"""
            )
            for tool in (docker, skopeo):
                tool.chmod(0o755)
            if batch:
                for role in ("gateway", "job-consumer"):
                    folder = root / "checked" / role / "layout"
                    folder.mkdir(parents=True)
                    (folder / "oci-layout").touch()
                if drift:
                    (folder.parent / "index.sha256").write_text("0" * 64)
            result = subprocess.run(
                ["bash", SCANNER, "batch", "checked"]
                if batch
                else ["bash", SCANNER, "oci", "."],
                cwd=root,
                env={
                    **os.environ,
                    "PATH": f"{root}:{os.environ['PATH']}",
                    "TEST_DIR": directory,
                    "FAIL": fail,
                },
                capture_output=True,
                check=False,
            )
            return result.returncode, (root / "scans").read_text().splitlines()

    def test_batch_scans_every_platform_and_rejects_digest_drift(self) -> None:
        for fail, drift in [("", False), ("arm64", False), ("", True)]:
            code, scans = self.scan(
                "amd64", "arm64", fail=fail, batch=True, drift=drift
            )
            self.assertEqual(scans, ["amd64", "arm64"] * 2)
            self.assertEqual(code == 0, not fail and not drift)

    def test_both_platforms_must_pass(self) -> None:
        for fail in ("", "amd64", "arm64"):
            with self.subTest(fail=fail):
                code, scans = self.scan("arm64", "amd64", fail=fail)
                self.assertEqual(scans, ["amd64", "arm64"])
                self.assertEqual(code, 1 if fail else 0)

    def test_missing_duplicate_or_unscanned_platform_blocks_publication(self) -> None:
        for arches in (
            ["amd64"],
            ["amd64", "arm64", "arm64"],
            ["amd64", "arm64", "s390x"],
        ):
            with self.subTest(arches=arches):
                code, scans = self.scan(*arches)
                self.assertNotEqual(code, 0)
                self.assertEqual(scans, [])
