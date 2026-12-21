"""Assemble native BuildKit OCI layouts without rewriting platform images or attestations."""

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from tools.lib.release import DIGEST, ROLES

INDEX = "application/vnd.oci.image.index.v1+json"
MANIFEST = "application/vnd.oci.image.manifest.v1+json"


def blob(layout: Path, digest: str) -> Path:
    if not re.fullmatch(DIGEST, digest):
        raise ValueError("Invalid OCI digest")
    return layout / "blobs" / "sha256" / digest[7:]


def copy_blob(source: Path, layout: Path, desc: dict[str, Any]) -> Path:
    digest = desc["digest"]
    src, dst = blob(source, digest), blob(layout, digest)
    if src.is_symlink() or src.stat().st_size != desc["size"]:
        raise ValueError("Invalid OCI blob")
    if not dst.exists():
        with src.open("rb") as f:
            if "sha256:" + hashlib.file_digest(f, "sha256").hexdigest() != digest:
                raise ValueError("Blob digest mismatch")
        os.link(src, dst)
    return dst


def combine(native: Path, role: str, layout: Path) -> None:
    if role not in ROLES:
        raise ValueError("Unknown role")
    (layout / "blobs/sha256").mkdir(parents=True)
    (layout / "oci-layout").write_text('{"imageLayoutVersion":"1.0.0"}')
    manifests = []
    for arch in ("amd64", "arm64"):
        source = native / arch / role

        entries = json.loads((source / "index.json").read_bytes())["manifests"]
        if len(entries) == 1 and entries[0]["mediaType"] == INDEX:
            entries = json.loads(copy_blob(source, layout, entries[0]).read_bytes())[
                "manifests"
            ]
        images = []
        attestations = []
        for item in entries:
            if item["mediaType"] != MANIFEST:
                raise ValueError("Expected OCI manifest")
            manifest = json.loads(copy_blob(source, layout, item).read_bytes())
            config = json.loads(
                copy_blob(source, layout, manifest["config"]).read_bytes()
            )
            for layer in manifest["layers"]:
                copy_blob(source, layout, layer)
            annotations = item.get("annotations", {})
            if annotations.get("vnd.docker.reference.type") == "attestation-manifest":
                attestations.append(annotations["vnd.docker.reference.digest"])
            else:
                if any(
                    v.get("os") != "linux" or v.get("architecture") != arch
                    for v in (config, item["platform"])
                ):
                    raise ValueError(f"Unexpected image for linux/{arch}")
                images.append(item["digest"])
            manifests.append(item)
        if len(images) != 1 or attestations != images:
            raise ValueError(f"Expected one attested image for linux/{arch}")

    # A single top-level descriptor lets skopeo select the combined index by default.
    root = {"schemaVersion": 2, "mediaType": INDEX, "manifests": manifests}
    raw = json.dumps(root, separators=(",", ":")).encode()
    digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    blob(layout, digest).write_bytes(raw)
    desc = {"mediaType": INDEX, "digest": digest, "size": len(raw)}
    (layout / "index.json").write_text(
        json.dumps({"schemaVersion": 2, "manifests": [desc]})
    )


if __name__ == "__main__":
    native, checked = map(Path, sys.argv[1:3])
    for name in sys.argv[3:]:
        combine(native, name, checked / name / "layout")
