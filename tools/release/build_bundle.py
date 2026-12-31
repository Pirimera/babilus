"""Build the portable Linux installer from a committed tree and its release pins."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.diagnostics.release_inventory import migrations
from tools.lib import deployment, release

# Keep optional training, developer tools, operator files and seed tenants out.
FILES = {
    "LICENSE",
    "NOTICE",
    "DEPENDENCIES.md",
    "packages/babilus-runtime/THIRD_PARTY.md",
    ".env.example",
    "deploy/install/init-job-keys.py",
    "deploy/install/init-console-keys.py",
    "deploy/install/portable.py",
    "tools/release/production-stack-up.sh",
    "tools/lib/release.py",
    "tools/lib/deployment.py",
    "tools/lib/gpu_qualification.py",
    "tools/lib/image_archive.py",
    "tools/lib/offline.py",
    "tools/diagnostics/gpu_probe.py",
    "packages/babilus-shared/src/babilus_shared/__init__.py",
    "packages/babilus-shared/src/babilus_shared/remote.py",
    "tools/lib/rollout.py",
    "tools/diagnostics/release_inventory.py",
    "database/schema/init.sql",
    "config/devices/profiles.yaml",
    "config/prompts/catalog.yaml",
    "config/providers/registry.yaml",
    "config/voices/default.yaml",
    *(
        f"config/models/{name}.yaml"
        for name in (
            "defaults",
            "gpu",
            "library",
            "manifest",
            "registry",
            "routing",
            "training",
        )
    ),
    *(
        f"deploy/profiles/{name}.json"
        for name in ("schema", "cpu-cloud", "cpu-remote", "nvidia-single")
    ),
    *(
        f"deploy/compose/{name}.yaml"
        for name in (
            "control",
            "web-console",
            "prod",
            "inference",
            "gpu",
            "offline-models",
        )
    ),
}
EXTRA = re.compile(
    r"database/migrations/[0-9]{3}_[a-z0-9_]+\.sql|config/schemas/[a-z0-9_]+\.v[0-9]+\.json"
)


def committed(root: Path, commit: str) -> dict[str, bytes]:
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise deployment.ReleaseError("Expected the full release revision")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True)
    if head.strip() != commit:
        raise deployment.ReleaseError("Expected the matching checkout")
    archive = subprocess.check_output(
        [
            "git",
            "archive",
            "--format=tar",
            commit,
            *sorted(FILES),
            "database/migrations",
            "config/schemas",
        ],
        cwd=root,
    )
    files = {}
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for item in tar:
            if item.name not in FILES and not EXTRA.fullmatch(item.name):
                continue
            if not item.isfile():
                raise deployment.ReleaseError("Expected a regular bundle file")
            data = tar.extractfile(item)
            if data is None:
                raise deployment.ReleaseError("Missing bundle file")
            files[item.name] = data.read()
    if FILES - files.keys() or not any(k.startswith("config/schemas/") for k in files):
        raise deployment.ReleaseError("Incomplete portable runtime")
    return files


def build(root: Path, commit: str, manifest: Path, output: Path) -> Path:
    content = manifest.read_text(encoding="utf-8")
    pins = release.parse_manifest(content)
    if pins["SOURCE_COMMIT"] != commit:
        raise deployment.ReleaseError("Expected the matching Rust release manifest")
    files = committed(root, commit)
    files["tools/lib/portable.py"] = files.pop("deploy/install/portable.py")
    files["__main__.py"] = (
        b'raise SystemExit("Verify with the trusted babilusctl.py launcher")\n'
    )
    for module in ("tools", "tools/lib", "tools/diagnostics"):
        files[f"{module}/__init__.py"] = b""
    files["release.env"] = content.encode()
    files[".release-source"] = (commit + "\n").encode()
    with tempfile.TemporaryDirectory() as tmp:
        extracted = Path(tmp)
        for name, data in files.items():
            dest = extracted / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        history = migrations(extracted)
        ollama = deployment.declared_ollama(extracted)
    metadata = {
        "format": 2,
        "source_commit": commit,
        "profiles": {
            "cpu-cloud": list(deployment.PLATFORMS),
            "cpu-remote": list(deployment.PLATFORMS),
            "nvidia-single": [deployment.LEGACY.platform],
        },
        "schema_version": len(history),
        "images": {role: pins[deployment.variable(role)] for role in release.ROLES}
        | {"ollama": ollama},
        "sha256": {
            name: hashlib.sha256(data).hexdigest() for name, data in files.items()
        },
    }
    files["portable.json"] = (
        json.dumps(metadata, indent=2, sort_keys=True) + "\n"
    ).encode()
    output.mkdir(parents=True, exist_ok=True)
    package = output / "babilus.pyz"
    with zipfile.ZipFile(package, "x") as bundle:
        for name, data in sorted(files.items()):
            # Stable timestamps and permissions, independent of the build host.
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            bundle.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
    digest = hashlib.sha256(package.read_bytes()).hexdigest()
    (output / "babilus.pyz.sha256").write_text(f"{digest}  babilus.pyz\n")
    return package


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("commit")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        print(build(release.ROOT, args.commit, args.manifest, args.output))
    except (deployment.ReleaseError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(
            str(exc) if isinstance(exc, deployment.ReleaseError) else type(exc).__name__
        )


if __name__ == "__main__":
    main()
