"""Load training targets and eval thresholds from config/models/training.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from babilus_shared.config_loader import clear_config_yaml_cache
from babilus_shared.models_bundle import load_models_bundle

# Sync API task → training target key in config/models/training.yaml
TASK_TO_TARGET: dict[str, str] = {
    "text_rewrite": "rewrite_tone",
    "text_generate": "headline_lead",
    "text_summarize": "rewrite_tone",
}

DEFAULT_EVAL = {
    "min_samples_light": 10,
    "min_samples_heavy": 50,
    "min_overall_score": 0.55,
    "auto_promote": False,
}


def get_training_targets() -> dict[str, Any]:
    value = load_models_bundle(anchor=Path(__file__)).get("training", {})
    return value if isinstance(value, dict) else {}


def resolve_training_target(task: str) -> str:
    return TASK_TO_TARGET.get(task, "rewrite_tone")


def get_target_config(task: str) -> dict[str, Any]:
    target_key = resolve_training_target(task)
    cfg = get_training_targets().get(target_key, {})
    return cfg if isinstance(cfg, dict) else {}


def get_eval_config(task: str) -> dict[str, Any]:
    cfg = get_target_config(task)
    eval_cfg = cfg.get("eval", {})
    merged = {**DEFAULT_EVAL, **(eval_cfg if isinstance(eval_cfg, dict) else {})}
    return merged


def min_samples_for_mode(task: str, mode: str) -> int:
    eval_cfg = get_eval_config(task)
    if mode == "heavy":
        return int(eval_cfg.get("min_samples_heavy", DEFAULT_EVAL["min_samples_heavy"]))
    return int(eval_cfg.get("min_samples_light", DEFAULT_EVAL["min_samples_light"]))


def clear_training_config_cache() -> None:
    clear_config_yaml_cache()
