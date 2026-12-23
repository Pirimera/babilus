"""Load the platform models config bundle (split under ``config/models/``)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .config_loader import config_path, load_config_yaml

SPLIT_ROUTING_FILE = "models/routing.yaml"


def uses_split_models_layout(
    *,
    config_dir: Path | None = None,
    anchor: Path | None = None,
    override: str | Path | None = None,
) -> bool:
    path = config_path(SPLIT_ROUTING_FILE, config_dir=config_dir, anchor=anchor, override=override)
    return path.is_file()


def routing_path(
    *,
    config_dir: Path | None = None,
    anchor: Path | None = None,
    override: str | Path | None = None,
) -> Path:
    """Resolve the file containing task_routing in either layout."""
    split = uses_split_models_layout(config_dir=config_dir, anchor=anchor, override=override)
    return config_path(
        SPLIT_ROUTING_FILE if split else "models.yaml",
        config_dir=config_dir,
        anchor=anchor,
        override=override,
    )


def load_models_bundle(
    *,
    config_dir: Path | None = None,
    anchor: Path | None = None,
    override: str | Path | None = None,
    routing_document: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """When given a routing snapshot, read companion fragments without touching caches."""
    if uses_split_models_layout(config_dir=config_dir, anchor=anchor, override=override):
        merged: dict[str, Any] = {}
        fragments = (
            "models/manifest.yaml",
            "models/defaults.yaml",
            "models/registry.yaml",
            SPLIT_ROUTING_FILE,
            "models/gpu.yaml",
            "models/training.yaml",
        )
        for relative in fragments:
            if relative == SPLIT_ROUTING_FILE and routing_document is not None:
                merged.update(routing_document)
                continue
            fragment = load_config_yaml(
                relative,
                config_dir=config_dir,
                anchor=anchor,
                override=override,
                use_cache=routing_document is None,
            )
            if isinstance(fragment, dict):
                merged.update(fragment)
        return merged

    if routing_document is not None:
        return routing_document
    legacy = load_config_yaml(
        "models.yaml", config_dir=config_dir, anchor=anchor, override=override
    )
    return legacy if isinstance(legacy, dict) else {}
