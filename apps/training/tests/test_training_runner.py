"""A dataset and ratings of old responses are not a trained and tested model."""

import json
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pytest

from training.dataset import manager
from training.eval.runner import run_eval
from training.fine_tune.runner import run_training
from training.promote import runner

_REPO_ROOT = Path(__file__).resolve().parents[3]
TASK = "text_rewrite"


@pytest.fixture
def dataset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(manager, "DEFAULT_ROOT", tmp_path / "datasets")
    monkeypatch.setattr(manager, "ADAPTER_ROOT", tmp_path / "adapters")
    monkeypatch.setenv("TRAINING_MODE", "light")
    folder = manager.dataset_path(TASK, date.today().isoformat())
    folder.mkdir(parents=True)
    sample = {"input": "input", "model_output": "output", "human_correction": "output", "rating": 5}
    (folder / "feedback.jsonl").write_text((json.dumps(sample) + "\n") * 10)
    return folder


@pytest.mark.parametrize("backend", ["", "unsloth", "axolotl"])
@pytest.mark.parametrize("dry_run", [False, True])
def test_export_never_claims_a_training_run(
    dataset: Path, monkeypatch: pytest.MonkeyPatch, backend: str, dry_run: bool
) -> None:
    monkeypatch.setenv("TRAINING_BACKEND", backend)
    result = run_training(task=TASK, dry_run=dry_run)
    assert result["status"] == ("dry_run" if dry_run else "dataset_prepared")
    assert result["samples"] == 10
    assert "adapter_path" not in result and "promote_model_id" not in result
    assert not manager.ADAPTER_ROOT.exists()
    assert not (dataset / "training-manifest.json").exists()
    assert len((dataset / "alpaca.jsonl").read_text().splitlines()) == 10


@pytest.mark.parametrize("target", [{}, {"base": None}, {"base": " "}])
def test_missing_base_model_is_not_replaced_by_a_default(
    dataset: Path, monkeypatch: pytest.MonkeyPatch, target: dict[str, object]
) -> None:
    monkeypatch.setattr("training.fine_tune.runner.get_target_config", lambda task: target)
    assert run_training(task=TASK)["reason"] == "no_base_model"
    assert not (dataset / "alpaca.jsonl").exists()


@pytest.mark.parametrize("state", ["stub_completed", "queued", "dry_run", "completed"])
def test_feedback_is_never_a_candidate_evaluation(dataset: Path, state: str) -> None:
    (dataset / "training-manifest.json").write_text(json.dumps({"status": state}))
    report = run_eval(task=TASK)
    assert report["status"] == "skipped"
    assert report["reason"] == "candidate_evaluation_unavailable"
    assert "overall_score" not in report
    assert report["feedback_metrics"]["overall_score"] == 1.0
    assert not (dataset / "eval-report.json").exists()


@pytest.mark.parametrize("switch", ["false", "FALSE", " false ", "0", "", "invalid"])
def test_explicit_disable_overrides_yaml(monkeypatch: pytest.MonkeyPatch, switch: str) -> None:
    monkeypatch.setattr(runner, "get_eval_config", lambda task: {"auto_promote": True})
    monkeypatch.setenv("AUTO_PROMOTE", switch)
    monkeypatch.setenv("TRAINING_DRY_RUN", "true")
    result = runner.run_auto_promote(
        task=TASK,
        manifest={"status": "completed", "base_model": "qwen3-30b-a3b"},
        eval_report={"status": "passed", "overall_score": 1},
    )
    assert result["reason"] == "auto_promote_disabled"
    assert not result.get("would_promote")


@pytest.mark.parametrize("dry_run", ["true", "false"])
@pytest.mark.parametrize("state", ["stub_completed", "queued", "dry_run", "completed"])
def test_untrusted_reports_cannot_trigger_promotion(
    monkeypatch: pytest.MonkeyPatch, dataset: Path, state: str, dry_run: str
) -> None:
    monkeypatch.setenv("AUTO_PROMOTE", "true")
    monkeypatch.setenv("TRAINING_DRY_RUN", dry_run)
    monkeypatch.setenv("PLATFORM_ADMIN_KEY", "synthetic-secret")
    manifest = {
        "status": state,
        "base_model": "qwen3-30b-a3b",
        "adapter_path": str(dataset),
        "run_id": "run-1",
    }
    report = {"status": "passed", "run_id": "run-1", "overall_score": 1.0, "sample_count": 1000}
    (dataset / "adapter_config.json").write_text("{}")
    (dataset / "adapter_model.safetensors").write_bytes(b"invalid")
    with patch("urllib.request.urlopen", side_effect=AssertionError("Unexpected network call")):
        result = runner.run_auto_promote(task=TASK, manifest=manifest, eval_report=report)
    assert result["status"] == "skipped" and not result.get("would_promote")


def test_weekly_script_cannot_force_auto_promotion() -> None:
    text = (_REPO_ROOT / "tools/models/weekly-train.sh").read_text()
    assert "AUTO_PROMOTE=true" not in text
    assert "/maintenance/" not in text
    assert "apps/training/.venv/bin/python" in text


def test_export_does_not_fall_back_to_unrelated_feedback(dataset: Path) -> None:
    other = manager.dataset_path("all", date.today().isoformat())
    other.mkdir(parents=True)
    (dataset / "feedback.jsonl").rename(other / "feedback.jsonl")
    assert run_training(task=TASK)["status"] == "skipped"
    assert run_eval(task=TASK)["reason"] == "feedback_missing"
    assert not (other / "alpaca.jsonl").exists()


def test_minimum_sample_count_applies_to_usable_pairs(dataset: Path) -> None:
    source = dataset / "feedback.jsonl"
    mixed = json.dumps({"task": "text_generate", "input": "x", "model_output": "y"})
    source.write_text(source.read_text().splitlines()[0] + "\n" + "{}\n" * 9 + mixed + "\n")
    result = run_training(task=TASK)
    assert result["status"] == "skipped" and result["reason"] == "insufficient_samples"
    assert result["samples"] == 1
    assert not (dataset / "dataset-manifest.json").exists()
