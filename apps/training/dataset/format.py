"""Convert feedback JSONL to instruction-tuning format."""

from __future__ import annotations

import json
from pathlib import Path


def export_alpaca_jsonl(feedback_path: Path, output_path: Path, *, task: str) -> int:
    """Write Alpaca-style rows for LoRA training. Returns row count."""
    count = 0
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with feedback_path.open(encoding="utf-8") as source, output_path.open("w", encoding="utf-8") as dest:
        for line in source:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            if row.get("task", task) != task:
                continue
            correction = (row.get("human_correction") or "").strip()
            model_output = (row.get("model_output") or "").strip()
            user_input = (row.get("input") or "").strip()
            if not user_input:
                continue
            output = correction or model_output
            if not output:
                continue
            instruction = _instruction_for_task(str(row.get("task") or task))
            dest.write(
                json.dumps(
                    {
                        "instruction": instruction,
                        "input": user_input,
                        "output": output,
                        "locale": row.get("locale"),
                        "rating": row.get("rating"),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            count += 1
    return count


def _instruction_for_task(task: str) -> str:
    mapping = {
        "text_rewrite": "Rewrite the text preserving meaning and improving clarity.",
        "text_summarize": "Summarize the text concisely.",
        "text_generate": "Generate text from the given brief.",
        "text_translate": "Translate the text accurately.",
    }
    return mapping.get(task, "Complete the language task for the input.")
