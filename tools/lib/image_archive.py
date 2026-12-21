"""Rebuild an OCI archive exclusively from the signed image roots and their children."""

from __future__ import annotations

import hashlib
import io
import json
import re
import tarfile
from pathlib import Path
from typing import IO, Any

from tools.lib.deployment import DIGEST, ReleaseError

INDEX = {
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
}
MANIFEST = {
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
}


def put(output: tarfile.TarFile, name: str, value: dict[str, Any]) -> None:
    data = json.dumps(value, separators=(",", ":")).encode()
    entry = tarfile.TarInfo(name)
    entry.size = len(data)
    output.addfile(entry, io.BytesIO(data))


class Blobs:
    """Never extract archive paths, forward tags or trust the transport's index."""

    def __init__(self, source: tarfile.TarFile, output: tarfile.TarFile):
        self.source = source
        self.output = output
        self.members: dict[str, tarfile.TarInfo] = {}
        self.written: set[str] = set()
        for count, member in enumerate(source):
            if count >= 16384:
                raise ReleaseError("Too many image archive entries")
            if not re.fullmatch(r"blobs/sha256/[0-9a-f]{64}", member.name):
                continue
            if (
                member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE)
                or member.issparse()
                or member.size < 0
                or member.name in self.members
            ):
                raise ReleaseError("Invalid or duplicate image blob")
            self.members[member.name] = member

    def copy(
        self, descriptor: dict[str, Any], *, document: bool = False
    ) -> dict[str, Any]:
        digest = descriptor["digest"]
        if not re.fullmatch(DIGEST, digest) or descriptor.get("urls"):
            raise ReleaseError("Expected a local SHA-256 image blob")
        name = "blobs/" + digest.replace(":", "/")
        member = self.members.get(name)
        if member is None or member.size != descriptor.get("size", member.size):
            raise ReleaseError("Missing or truncated image blob")
        if not document and name in self.written:
            return {}
        if document and member.size > 8 * 1024 * 1024:
            raise ReleaseError("Oversized image metadata")
        stream = self.source.extractfile(member)
        if stream is None:
            raise ReleaseError("Unreadable image blob")
        # Hash exactly the data written to the private output snapshot. Layers
        # can be many GiB, so only buffer the small JSON documents.
        with stream:
            data = stream.read() if document else b""
            checksum = hashlib.sha256(data)
            if name not in self.written:
                entry = tarfile.TarInfo(name)
                entry.size = member.size
                if document:
                    self.output.addfile(entry, io.BytesIO(data))
                else:
                    with io.BufferedReader(HashReader(stream, checksum)) as reader:
                        self.output.addfile(entry, reader)
                self.written.add(name)
            if "sha256:" + checksum.hexdigest() != digest:
                raise ReleaseError("Image blob checksum mismatch")
        if not document:
            return {}
        value = json.loads(data)
        if not isinstance(value, dict):
            raise ReleaseError("Invalid image metadata")
        return value

    def image(self, ref: str, platform: str) -> dict[str, Any]:
        repo, digest = ref.split("@")
        root = self.copy({"digest": digest}, document=True)
        media = root["mediaType"]
        manifest = root
        if media in INDEX:
            matches = [
                item
                for item in root["manifests"]
                if target(item.get("platform", {})) == platform
            ]
            if len(matches) != 1 or matches[0]["mediaType"] not in MANIFEST:
                raise ReleaseError(
                    "Expected exactly one image for the requested platform"
                )
            manifest = self.copy(matches[0], document=True)
        if (
            root["schemaVersion"] != 2
            or manifest["schemaVersion"] != 2
            or manifest["mediaType"] not in MANIFEST
        ):
            raise ReleaseError("Unsupported image manifest")
        config = self.copy(manifest["config"], document=True)
        if target(config) != platform:
            raise ReleaseError("Image architecture differs from the deployment profile")
        for layer in manifest["layers"]:
            self.copy(layer)
        # containerd can import digest-only names. No mutable tag is needed.
        canonical = "docker.io/" + ref if repo == "ollama/ollama" else ref
        return {
            "mediaType": media,
            "digest": digest,
            "size": self.members["blobs/" + digest.replace(":", "/")].size,
            "annotations": {"io.containerd.image.name": canonical},
        }


class HashReader(io.RawIOBase):
    def __init__(self, source: IO[bytes], checksum: Any):
        self.source = source
        self.checksum = checksum

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        data = self.source.read(len(buffer))
        self.checksum.update(data)
        buffer[: len(data)] = data
        return len(data)


def target(value: dict[str, Any]) -> str:
    return f"{value.get('os')}/{value.get('architecture')}"


def rebuild(source: Path, destination: Path, images: list[str], platform: str) -> None:
    """Accept uncompressed Docker/containerd exports. Write only the requested graph."""
    if not source.is_file():
        raise ReleaseError("Expected a regular image archive")
    try:
        with (
            tarfile.open(source, "r:") as archive,
            tarfile.open(destination, "x:") as clean,
        ):
            blobs = Blobs(archive, clean)
            roots = [blobs.image(image, platform) for image in images]
            put(clean, "oci-layout", {"imageLayoutVersion": "1.0.0"})
            put(clean, "index.json", {"schemaVersion": 2, "manifests": roots})
    except (
        tarfile.TarError,
        EOFError,
        KeyError,
        TypeError,
        AttributeError,
        ValueError,
    ) as exc:
        raise ReleaseError("Invalid image archive or manifest") from exc
