"""Test OCI assembly using two minimal BuildKit-style exports."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tools.ci.image_index import INDEX, MANIFEST, blob, combine


def put(root: Path, value: object) -> dict[str, Any]:
    raw = json.dumps(value).encode()
    digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    blob(root, digest).write_bytes(raw)
    return {"digest": digest, "size": len(raw)}


def export(root: Path, arch: str) -> list[dict[str, Any]]:
    (root / "blobs/sha256").mkdir(parents=True)
    platform = {"os": "linux", "architecture": arch}
    layer = put(root, "test layer")
    image = {
        **put(root, {"config": put(root, platform), "layers": [layer]}),
        "platform": platform,
        "mediaType": MANIFEST,
    }
    proof = {
        **put(
            root, {"config": put(root, {}), "layers": [put(root, arch + " provenance")]}
        ),
        "mediaType": MANIFEST,
        "annotations": {
            "vnd.docker.reference.type": "attestation-manifest",
            "vnd.docker.reference.digest": image["digest"],
        },
    }
    return [image, proof]


class ImageIndexTests(unittest.TestCase):
    def test_merge_preserves_children_and_rejects_invalid_layouts(self) -> None:
        for case in (
            "valid",
            "wrong-arch",
            "duplicate",
            "missing-proof",
            "duplicate-proof",
            "wrong-proof",
            "corrupt",
        ):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                layout = root / "output"
                expected = []
                for arch in ("amd64", "arm64"):
                    native = root / arch / "valkey"
                    entries = export(native, arch)
                    if arch == "arm64":
                        if case == "wrong-arch":
                            entries[0]["platform"]["architecture"] = "amd64"
                        if case == "duplicate":
                            entries.append(entries[0])
                        if case == "duplicate-proof":
                            entries.append(entries[1])
                        if case == "missing-proof":
                            entries.pop()
                        if case == "wrong-proof":
                            entries[1]["annotations"]["vnd.docker.reference.digest"] = (
                                "unrelated"
                            )
                        if case == "corrupt":
                            file = blob(native, entries[0]["digest"])
                            file.write_bytes(b"x" * file.stat().st_size)
                    expected.extend(entries)
                    if arch == "amd64":
                        entries = [
                            {**put(native, {"manifests": entries}), "mediaType": INDEX}
                        ]
                    (native / "index.json").write_text(
                        json.dumps({"manifests": entries})
                    )
                if case != "valid":
                    with self.assertRaises(ValueError):
                        combine(root, "valkey", layout)
                    continue
                combine(root, "valkey", layout)
                desc = json.loads((layout / "index.json").read_bytes())["manifests"][0]
                result = blob(layout, desc["digest"]).read_bytes()
                self.assertEqual(
                    "sha256:" + hashlib.sha256(result).hexdigest(), desc["digest"]
                )
                self.assertEqual(json.loads(result)["manifests"], expected)
