import json
import unittest
from typing import Any

from tools.diagnostics.blind_review import replay, report, simulate


class ReviewTests(unittest.TestCase):
    def test_simulated_critical_error_is_task_specific(self) -> None:
        packet, review = simulate("legal.clauses")
        self.assertNotIn("fixture-", json.dumps(packet))
        self.assertTrue(packet["simulation"] and review["simulation"])
        self.assertEqual(review["recommendation"], "rollback")
        self.assertEqual(
            review["results"]["candidate"]["missing"], ["latency_ms", "total_tokens"]
        )
        self.assertEqual(simulate("publishing.brief")[1]["recommendation"], "review")

    def test_identical_requests_and_tamper_rejection(self) -> None:
        calls: list[str] = []

        def run(model: str, task: str, body: dict[str, Any]) -> dict[str, Any]:
            calls.append(json.dumps(body))
            body.clear()
            return {
                "output": {
                    "status": "insufficient_evidence",
                    "items": [],
                    "missing": ["Ek B"],
                },
                "attempts": 2,
            }

        packet, key = replay(
            "legal.clauses", "LEG-02", ("A", "B"), run, simulation=True
        )
        self.assertEqual(calls[0], calls[1])
        with self.assertRaises(ValueError):
            report(packet, key)
        for sheet in packet["sheets"].values():
            sheet["review"].update(status_correct=True, missing_correct=True)
        self.assertEqual(report(packet, key)["results"]["baseline"]["attempts"], 2)
        packet["request"]["version"] = "unexpected"
        with self.assertRaises(ValueError):
            report(packet, key)
