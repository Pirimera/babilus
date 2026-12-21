#!/usr/bin/env python3
"""Load model registry entries from config/models/registry.yaml (or legacy models.yaml)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import yaml


def repo_root_from(path: str | Path | None) -> Path:
    if path is not None and str(path).strip():
        return Path(path).expanduser().resolve()
    return Path(__file__).resolve().parents[2]


def load_registry(repo_root: Path) -> dict[str, Any]:
    registry_path = repo_root / "config/models/registry.yaml"
    if registry_path.is_file():
        doc = yaml.safe_load(registry_path.read_text(encoding="utf-8")) or {}
        registry = doc.get("registry")
        return registry if isinstance(registry, dict) else {}

    legacy_path = repo_root / "config/models.yaml"
    if legacy_path.is_file():
        doc = yaml.safe_load(legacy_path.read_text(encoding="utf-8")) or {}
        registry = doc.get("registry")
        return registry if isinstance(registry, dict) else {}

    return {}


def registry_meta(model_id: str, repo_root: Path) -> dict[str, Any]:
    meta = load_registry(repo_root).get(model_id)
    return meta if isinstance(meta, dict) else {}


def registry_field(model_id: str, field: str, repo_root: Path) -> Any:
    return registry_meta(model_id, repo_root).get(field)


def list_entries(repo_root: Path) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for model_id, meta in load_registry(repo_root).items():
        family = meta.get("family", "") if isinstance(meta, dict) else ""
        rows.append((str(family), str(model_id)))
    return rows


def _print_field(model_id: str, field: str, repo_root: Path) -> int:
    value = registry_field(model_id, field, repo_root)
    if value is not None:
        print(value)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(argv or sys.argv[1:])
    if not args:
        print("usage: load_registry.py list [REPO_ROOT]", file=sys.stderr)
        print("       load_registry.py field MODEL_ID FIELD [REPO_ROOT]", file=sys.stderr)
        return 2

    command = args.pop(0)
    if command == "list":
        repo_root = repo_root_from(args[0] if args else None)
        for family, model_id in list_entries(repo_root):
            print(f"{family}\t{model_id}")
        return 0

    if command == "field":
        if len(args) < 2:
            print("usage: load_registry.py field MODEL_ID FIELD [REPO_ROOT]", file=sys.stderr)
            return 2
        model_id, field, *rest = args
        repo_root = repo_root_from(rest[0] if rest else None)
        return _print_field(model_id, field, repo_root)

    print(f"unknown command: {command}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
