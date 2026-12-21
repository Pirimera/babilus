#!/usr/bin/env python3
"""Export feedback, prepare the dataset and report promotion eligibility."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps"))

from training.eval.runner import run_eval
from training.feedback.ingest import DEFAULT_DATABASE_URL, export_feedback_jsonl
from training.fine_tune.runner import run_training
from training.promote.runner import run_auto_promote


def main() -> None:
    if not os.environ.get("TRAINING_TENANT_ID", "").strip():
        print(json.dumps({"status": "skipped", "reason": "training_tenant_required"}))
        return
    task = os.environ.get("TRAINING_TASK", "text_rewrite")
    mode = os.environ.get("TRAINING_MODE", "light").lower()
    dry_run = os.environ.get("TRAINING_DRY_RUN", "false").lower() == "true"
    database_url = os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)
    asyncio.run(
        export_feedback_jsonl(
            tenant_id=os.environ["TRAINING_TENANT_ID"],
            database_url=database_url.replace("@postgres:", "@127.0.0.1:"),
            task=task,
        )
    )
    manifest = run_training(task=task, dry_run=dry_run)
    report = run_eval(task=task, mode=mode)
    promotion = run_auto_promote(task=task, manifest=manifest, eval_report=report)
    print(
        json.dumps(
            {"dataset": manifest, "evaluation": report, "promotion": promotion},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
