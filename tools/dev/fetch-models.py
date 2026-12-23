#!/usr/bin/env python3
"""Download the model files a worker ships with and verify size and SHA-256.

The worker's models.json pins every file. A project without one needs nothing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import ssl
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def matches(path: Path, item: dict[str, object]) -> bool:
    return (
        path.is_file()
        and path.stat().st_size == item["size"]
        and hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"]
    )


def context() -> ssl.SSLContext:
    # The runtime image has no system certificates. Its environment has certifi.
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


def fetch(item: dict[str, object], target: Path) -> None:
    url, size = str(item["url"]), int(str(item["size"]))
    if not url.startswith("https://"):
        raise SystemExit(f"Refusing {item['name']}: HTTPS required")
    with urllib.request.urlopen(url, timeout=60, context=context()) as response:
        data = response.read(size + 1)
    if len(data) != size or hashlib.sha256(data).hexdigest() != item["sha256"]:
        raise SystemExit(f"Unexpected content for {item['name']}")
    partial = target.with_name(target.name + ".partial")
    partial.write_bytes(data)
    partial.chmod(0o644)
    partial.replace(target)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", help="for example workers/face")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    project = ROOT / args.project
    if not (project / "pyproject.toml").is_file():
        sys.exit(f"Unknown project: {args.project}")
    lock = project / "models.json"
    if not lock.is_file():
        return
    output = args.output or project / "models"
    output.mkdir(parents=True, exist_ok=True)
    for item in json.loads(lock.read_text(encoding="utf-8")):
        target = output / item["name"]
        if not matches(target, item):
            fetch(item, target)
        print(f"{item['name']} verified")


if __name__ == "__main__":
    main()
