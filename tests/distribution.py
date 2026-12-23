"""Verify source license metadata and render the locked Cargo dependency inventory."""

import argparse
import hashlib
import json
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LICENSE_HASH = "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"
REGISTRY = "registry+https://github.com/rust-lang/crates.io-index"


def inventory() -> str:
    metadata = json.loads(
        subprocess.check_output(
            ["cargo", "metadata", "--locked", "--format-version", "1"], cwd=ROOT
        )
    )
    locked = tomllib.loads((ROOT / "Cargo.lock").read_text())["package"]
    versions = {(row["name"], row["version"]) for row in locked}
    rows = []
    for pkg in metadata["packages"]:
        name, version = pkg["name"], pkg["version"]
        versions.remove((name, version))
        if pkg["id"] in metadata["workspace_members"]:
            if pkg["license"] != "Apache-2.0" or pkg["publish"] != []:
                raise ValueError(f"Review license or publish settings for {name}")
            continue
        if pkg["source"] != REGISTRY or not pkg["license"]:
            raise ValueError(f"Review source or license for {name}")
        link = f"https://crates.io/crates/{name}/{version}"
        rows.append(f"| [{name}]({link}) | {version} | `{pkg['license']}` |")
    if versions:
        raise ValueError("Lockfile contains packages missing from cargo metadata")
    return (
        f"""# Third-party Cargo dependencies

This source distribution references {len(rows)} external package versions.
The table includes build and target-specific dependencies across the entire
[lockfile](Cargo.lock), which records the archive checksums. It reports the
license expressions declared by upstream authors. No external crate archives
or compiled binaries are bundled here.

Run `python3 -I tests/distribution.py --write` after a reviewed lockfile change.
Check the [AVIF notice](packages/babilus-runtime/THIRD_PARTY.md) and collect the
licenses and notices that apply to each artifact before distributing binaries.

| Package and source | Version | Upstream license |
| --- | --- | --- |
"""
        + "\n".join(sorted(rows))
        + "\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if hashlib.sha256((ROOT / "LICENSE").read_bytes()).hexdigest() != LICENSE_HASH:
        raise ValueError("Expected the Apache Software Foundation's Apache-2.0 text")
    notice = (ROOT / "NOTICE").read_text()
    if not notice.startswith("Babilus\n") or "Pirimera" not in notice:
        raise ValueError("Missing project attribution")
    projects = (
        subprocess.check_output(["git", "ls-files", "-z", "*/pyproject.toml"], cwd=ROOT)
        .decode()
        .strip("\0")
        .split("\0")
    )
    for path in projects:
        metadata = tomllib.loads((ROOT / path).read_text())
        if metadata["project"].get("license") != "Apache-2.0":
            raise ValueError(f"Review the Python license for {path}")
    target = ROOT / "DEPENDENCIES.md"
    expected = inventory()
    if args.write:
        target.write_text(expected, newline="\n")
    elif target.read_text() != expected:
        raise ValueError("Refresh DEPENDENCIES.md and review the changes")
    print("Source license, workspace metadata and dependency inventory verified")


if __name__ == "__main__":
    main()
