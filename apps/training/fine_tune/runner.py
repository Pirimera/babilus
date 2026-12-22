"""Prepare a dataset. A configured backend name alone cannot start training."""

from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

from training.config import (
    get_target_config,
    min_samples_for_mode,
    resolve_training_target,
)
from training.dataset.format import export_alpaca_jsonl
from training.dataset.manager import dataset_path


def find_latest_dataset(task: str = "text_rewrite") -> Path | None:
    today = date.today().isoformat()
    candidate = dataset_path(task, today) / "feedback.jsonl"
    return candidate if candidate.is_file() and candidate.stat().st_size > 0 else None


def run_training(*, task: str = "text_rewrite", dry_run: bool = False) -> dict[str, object]:
    mode = os.environ.get("TRAINING_MODE", "light").lower()
    if mode not in {"light", "heavy"}:
        mode = "light"

    dataset = find_latest_dataset(task)
    if dataset is None:
        return {"status": "skipped", "reason": "no_dataset", "task": task, "mode": mode}

    target_key = resolve_training_target(task)
    target_cfg = get_target_config(task)
    base_model = target_cfg.get("base")
    if not isinstance(base_model, str) or not base_model.strip():
        return {"status": "skipped", "reason": "no_base_model", "task": task, "mode": mode}
    alpaca_file = dataset.parent / "alpaca.jsonl"
    alpaca_rows = export_alpaca_jsonl(dataset, alpaca_file, task=task)
    required = min_samples_for_mode(task, mode)
    if alpaca_rows < required or alpaca_rows == 0:
        return {
            "status": "skipped",
            "reason": "insufficient_samples" if alpaca_rows else "no_trainable_rows",
            "task": task,
            "samples": alpaca_rows,
            "required": required,
            "mode": mode,
        }

    # Keep exports separate from the artifacts of any actual trainer.
    manifest = {
        "status": "dry_run" if dry_run else "dataset_prepared",
        "task": task,
        "target": target_key,
        "mode": mode,
        "dataset": str(dataset),
        "alpaca_dataset": str(alpaca_file),
        "samples": alpaca_rows,
        "base_model": base_model,
        "method": target_cfg.get("method", "lora"),
        "rank": target_cfg.get("rank", 16),
    }
    manifest_path = dataset.parent / "dataset-manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    manifest["manifest_path"] = str(manifest_path)
    return manifest


def main() -> None:
    task = os.environ.get("TRAINING_TASK", "text_rewrite")
    dry_run = os.environ.get("TRAINING_DRY_RUN", "false").lower() == "true"
    result = run_training(task=task, dry_run=dry_run)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
