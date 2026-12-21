"""Training pipeline unit tests (stdlib only)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from training.dataset.format import export_alpaca_jsonl
from training.eval.runner import score_feedback_rows


class EvalMetricsTest(unittest.TestCase):
    def test_score_feedback_rows_computes_overall_score(self) -> None:
        rows = [
            {
                "input": "hello",
                "model_output": "hi",
                "human_correction": "hello",
                "rating": 4,
            },
            {
                "input": "world",
                "model_output": "world",
                "human_correction": "",
                "rating": 5,
            },
        ]
        metrics = score_feedback_rows(rows)
        self.assertEqual(metrics["sample_count"], 2)
        self.assertGreater(metrics["overall_score"], 0.0)
        self.assertLessEqual(metrics["overall_score"], 1.0)


class AlpacaExportTest(unittest.TestCase):
    def test_export_alpaca_prefers_human_correction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            feedback = root / "feedback.jsonl"
            feedback.write_text(
                json.dumps(
                    {
                        "task": "text_rewrite",
                        "input": "bad text",
                        "model_output": "bad text",
                        "human_correction": "good text",
                        "rating": 3,
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            output = root / "alpaca.jsonl"
            count = export_alpaca_jsonl(feedback, output, task="text_rewrite")
            self.assertEqual(count, 1)
            row = json.loads(output.read_text(encoding="utf-8").strip())
            self.assertEqual(row["output"], "good text")


if __name__ == "__main__":
    unittest.main()
