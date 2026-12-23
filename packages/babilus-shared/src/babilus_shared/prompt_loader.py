"""Shared prompt YAML loading — default + locale overlay (no tenant merge)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .config_loader import config_path, load_config_yaml

PROMPT_CATALOG_FILE = "prompts/catalog.yaml"
SUPPORTED_LOCALES = ("tr", "en", "ar")
VISION_TASKS = frozenset({"labels", "moderation"})

VISION_TASK_FALLBACKS: dict[str, str] = {
    "labels": (
        "List distinct visible objects, people, clothing, and scene elements. "
        'Return a JSON array of objects with "name" (short singular noun) and '
        '"confidence" (0-1 float). Include at most 15 items — no duplicates, '
        "omit tiny background clutter. Locale context: {locale}. Reply with JSON only."
    ),
    "moderation": (
        "Assess whether this image is safe for editorial news publishing. "
        'Reply with JSON only: {{"safe": boolean, "categories": {{}}}}. '
        "Locale context: {locale}."
    ),
}


def normalize_locale(locale: str) -> str:
    return locale.strip().lower().split("-")[0] or "en"


class PromptCatalogMigrationRequired(RuntimeError):
    """A volume contains split prompt files but no consolidated catalog."""


def prompt_catalog_path(
    *,
    config_dir: Path | None = None,
    anchor: Path | None = None,
    override: str | Path | None = None,
) -> Path:
    path = config_path(
        PROMPT_CATALOG_FILE, config_dir=config_dir, anchor=anchor, override=override
    )
    if not path.is_file() and any(
        (path.parent / f"{section}.yaml").is_file() for section in ("default", *SUPPORTED_LOCALES)
    ):
        raise PromptCatalogMigrationRequired("Prompt catalog migration required")
    return path


def load_prompt_catalog(
    *,
    config_dir: Path | None = None,
    anchor: Path | None = None,
    override: str | Path | None = None,
    use_cache: bool = True,
) -> dict[str, Any]:
    catalog = load_config_yaml(
        PROMPT_CATALOG_FILE,
        config_dir=config_dir,
        anchor=anchor,
        override=override,
        use_cache=use_cache,
    )
    if not catalog:
        prompt_catalog_path(config_dir=config_dir, anchor=anchor, override=override)
    return catalog


def _prompt_mapping(value: object, part: str) -> dict[str, Any]:
    """An invalid node is a validation failure for the entire YAML document."""
    if isinstance(value, dict):
        return value
    raise ValueError(f"invalid prompt {part}")


def validate_prompt_catalog(document: dict[str, Any]) -> None:
    if document and "default" not in document:
        raise ValueError("missing default prompt section")
    for section in ("default", *SUPPORTED_LOCALES):
        doc = _prompt_mapping(document.get(section, {}), "section")
        tasks = _prompt_mapping(doc.get("tasks", {}), "section")
        if type(doc.get("version", 1)) is not int or not isinstance(doc.get("text_label", ""), str):
            raise ValueError("invalid prompt metadata")
        for raw in tasks.values():
            entry = _prompt_mapping(raw, "task")
            for field in ("instruction", "tone", "style"):
                value = entry.get(field)
                if value is not None and not isinstance(value, str):
                    raise ValueError("invalid prompt field")


def task_entry(doc: dict[str, Any], task: str) -> dict[str, Any] | None:
    tasks = doc.get("tasks", {})
    if not isinstance(tasks, dict):
        return None
    entry = tasks.get(task, {})
    return entry if isinstance(entry, dict) else None


def task_instruction(doc: dict[str, Any], task: str) -> str | None:
    entry = task_entry(doc, task)
    if entry is None:
        return None
    instruction = entry.get("instruction")
    if isinstance(instruction, str) and instruction.strip():
        return instruction.strip()
    return None


def resolve_platform_instruction(
    task: str,
    locale: str,
    *,
    config_dir: Path | None = None,
    anchor: Path | None = None,
    override: str | Path | None = None,
    fallback_instruction: str | None = None,
) -> str:
    """Read both layers together. Vision workers have no cache invalidation listener."""
    catalog = load_prompt_catalog(
        config_dir=config_dir, anchor=anchor, override=override, use_cache=False
    )
    normalized = normalize_locale(locale)
    if normalized in SUPPORTED_LOCALES:
        localized = task_instruction(catalog.get(normalized, {}), task)
        if localized:
            return localized
    return task_instruction(catalog.get("default", {}), task) or fallback_instruction or ""


def resolve_vision_prompt(
    task: str,
    locale: str,
    *,
    config_dir: Path | None = None,
    anchor: Path | None = None,
    override: str | Path | None = None,
) -> str:
    """Resolve labels/moderation prompts for vision workers."""
    return resolve_platform_instruction(
        task,
        locale,
        config_dir=config_dir,
        anchor=anchor,
        override=override,
        fallback_instruction=VISION_TASK_FALLBACKS.get(task, ""),
    )
