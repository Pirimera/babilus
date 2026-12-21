"""Measure historical feedback quality separately from candidate evaluation."""

from __future__ import annotations

import json
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path
from statistics import mean
from typing import Any

from training.dataset.manager import dataset_path


def _similarity(left: str, right: str) -> float:
    if not left and not right:
        return 1.0
    if not left or not right:
        return 0.0
    return SequenceMatcher(None, left, right).ratio()


def _load_feedback_rows(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
    return rows


def score_feedback_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    ratings: list[float] = []
    correction_gaps: list[float] = []

    for row in rows:
        rating = row.get("rating")
        if isinstance(rating, int) and 1 <= rating <= 5:
            ratings.append(rating / 5.0)

        correction = (row.get("human_correction") or "").strip()
        model_output = (row.get("model_output") or "").strip()
        if correction:
            gap = 1.0 - _similarity(model_output, correction)
            correction_gaps.append(gap)

    avg_rating = mean(ratings) if ratings else 0.0
    avg_gap = mean(correction_gaps) if correction_gaps else 0.0
    alignment = 1.0 - avg_gap if correction_gaps else avg_rating

    if correction_gaps and ratings:
        overall_score = (avg_rating * 0.35) + (alignment * 0.65)
    elif correction_gaps:
        overall_score = alignment
    elif ratings:
        overall_score = avg_rating
    else:
        overall_score = 0.0

    return {
        "sample_count": len(rows),
        "rated_samples": len(ratings),
        "corrected_samples": len(correction_gaps),
        "avg_rating_normalized": round(avg_rating, 4),
        "alignment_score": round(alignment, 4),
        "overall_score": round(overall_score, 4),
    }


def run_eval(*, task: str = "text_rewrite", mode: str = "light") -> dict[str, object]:
    today = date.today().isoformat()
    feedback_path = dataset_path(task, today) / "feedback.jsonl"
    if not feedback_path.is_file():
        return {"status": "skipped", "reason": "feedback_missing", "task": task}

    # Historical ratings describe past responses. They cannot demonstrate how a
    # candidate performs against the active model on independent inputs.
    report = {
        "status": "skipped",
        "reason": "candidate_evaluation_unavailable",
        "task": task,
        "mode": mode,
        "feedback_metrics": score_feedback_rows(_load_feedback_rows(feedback_path)),
    }
    report_path = feedback_path.parent / "feedback-metrics.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    import os

    task = os.environ.get("TRAINING_TASK", "text_rewrite")
    mode = os.environ.get("TRAINING_MODE", "light").lower()
    print(json.dumps(run_eval(task=task, mode=mode), indent=2))


if __name__ == "__main__":
    main()
