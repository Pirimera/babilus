"""Report why automatic promotion cannot run. No trusted evaluator is installed."""

from __future__ import annotations

import json
import os
from typing import Any

from training.config import get_eval_config


def _auto_promote_requested(task: str) -> bool:
    switch = os.environ.get("AUTO_PROMOTE")
    if switch is not None:
        return switch.strip().lower() == "true"
    return get_eval_config(task).get("auto_promote") is True


def run_auto_promote(
    *,
    eval_report: dict[str, Any],
    manifest: dict[str, Any],
    task: str,
) -> dict[str, Any]:
    """Diagnostic only. A report or a caller-supplied path is never proof of activation."""
    if not _auto_promote_requested(task):
        reason = "auto_promote_disabled"
    elif manifest.get("status") != "completed":
        reason = "training_incomplete"
    elif eval_report.get("status") != "passed":
        reason = "eval_not_passed"
    else:
        # A trusted trainer, independent comparison and worker load verification
        # must exist before any code may send a promotion request.
        reason = "verified_promotion_unavailable"
    return {"status": "skipped", "reason": reason, "task": task}


def main() -> None:
    task = os.environ.get("TRAINING_TASK", "text_rewrite")
    # Never reuse a previous run's manifest or evaluation by date.
    print(json.dumps(run_auto_promote(task=task, eval_report={}, manifest={}), indent=2))


if __name__ == "__main__":
    main()
