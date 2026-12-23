"""Shared YAML config loading and ``BABILUS_CONFIG_DIR`` resolution."""

from __future__ import annotations

import os
from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml

_DOCKER_DEFAULT_CONFIG_DIR = Path("/app/config")

_yaml_cache: dict[tuple[str, str], dict[str, Any]] = {}


def resolve_config_dir(*, anchor: Path | None = None, override: str | Path | None = None) -> Path:
    """Resolve the platform config directory.

    Priority: explicit override → ``BABILUS_CONFIG_DIR`` → consumer config directory → ``/app/config`` (container default).
    """
    if override is not None and str(override).strip():
        return Path(override).expanduser().resolve()

    env = os.environ.get("BABILUS_CONFIG_DIR", "").strip()
    if env:
        return Path(env).expanduser().resolve()

    # Resolve deployment data from the caller, never from site-packages.
    start = anchor.resolve() if anchor is not None else Path.cwd()
    if start.is_file():
        start = start.parent

    for base in (start, *start.parents):
        candidate = base / "config"
        if candidate.is_dir():
            return candidate.resolve()

    return _DOCKER_DEFAULT_CONFIG_DIR


def config_path(
    relative_path: str,
    *,
    config_dir: Path | None = None,
    anchor: Path | None = None,
    override: str | Path | None = None,
) -> Path:
    """Return an absolute path under the resolved config directory."""
    root = config_dir or resolve_config_dir(anchor=anchor, override=override)
    # An existing installation may have local edits in the original flat catalogs.
    modern = {
        "providers.yaml": "providers/registry.yaml",
        "device-profiles.yaml": "devices/profiles.yaml",
    }.get(relative_path)
    path = root / relative_path
    if modern:
        try:
            path.stat()
        except FileNotFoundError:
            return root / modern
    return path


def load_config_yaml(
    relative_path: str,
    *,
    config_dir: Path | None = None,
    anchor: Path | None = None,
    override: str | Path | None = None,
    default: dict[str, Any] | None = None,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Load a YAML document from ``config/<relative_path>`` with in-process cache."""
    root = config_dir or resolve_config_dir(anchor=anchor, override=override)
    cache_key = (str(root.resolve()), relative_path)
    cache = _yaml_cache
    cached = cache.get(cache_key) if use_cache else None
    if cached is not None:
        return cached

    path = config_path(relative_path, config_dir=root)
    if not path.is_file():
        doc = deepcopy(default) if default is not None else {}
    else:
        with path.open(encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
        doc = data if isinstance(data, dict) else (deepcopy(default) if default is not None else {})
    if use_cache:
        cache[cache_key] = doc
    return doc


def clear_config_yaml_cache() -> None:
    # A reader parsing a prior inode must not repopulate the new cache on completion.
    global _yaml_cache
    _yaml_cache = {}
