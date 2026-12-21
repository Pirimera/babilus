#!/usr/bin/env python3
"""Unit tests for registry-driven model install plans."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_LIB = Path(__file__).resolve().parent
if str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))

from model_install_plan import build_install_plan  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]


class ModelInstallPlanTests(unittest.TestCase):
    def test_turkish_gemma_hf_only(self) -> None:
        plan = build_install_plan("turkish-gemma-9b-t1", REPO_ROOT, model_type="llm")
        self.assertFalse(plan.error, plan.error)
        self.assertEqual(plan.model_type, "llm")
        self.assertEqual(len(plan.steps), 1)
        self.assertEqual(plan.steps[0].action, "hf_download")

    def test_qwen_llm_ollama_with_hf_fallback(self) -> None:
        plan = build_install_plan("qwen3-30b-a3b", REPO_ROOT, model_type="llm")
        self.assertFalse(plan.error, plan.error)
        self.assertEqual(plan.steps[0].action, "ollama_pull")
        self.assertEqual(plan.steps[0].ollama_tag, "qwen3:30b-a3b")
        self.assertEqual(plan.steps[1].action, "hf_download")
        self.assertTrue(plan.steps[1].optional)

    def test_face_composite(self) -> None:
        plan = build_install_plan("auraface-v1-tr-celeb", REPO_ROOT, model_type="face")
        self.assertFalse(plan.error, plan.error)
        actions = [step.action for step in plan.steps]
        self.assertEqual(actions, ["hf_download", "write_file"])

    def test_sdxl_base_and_lora(self) -> None:
        plan = build_install_plan("sdxl-editorial-v1", REPO_ROOT, model_type="image_gen")
        self.assertFalse(plan.error, plan.error)
        actions = [step.action for step in plan.steps]
        self.assertEqual(actions[0], "hf_download")
        self.assertIn("lora_copy_local", actions)
        self.assertIn("lora_placeholder", actions)

    def test_family_type_mismatch_errors(self) -> None:
        plan = build_install_plan("qwen3-30b-a3b", REPO_ROOT, model_type="vlm")
        self.assertIn("does not match", plan.error)


if __name__ == "__main__":
    unittest.main()
