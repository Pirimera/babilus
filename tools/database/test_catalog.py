"""Config cross-reference validation tests."""

from __future__ import annotations

from copy import deepcopy

import pytest

from tools.ci.catalog import CONFIG_DIR, collect_config_issues, load_models_bundle


def get_models_doc():
    return load_models_bundle(config_dir=CONFIG_DIR)


def test_collect_config_issues_is_empty_for_repo_defaults() -> None:
    issues = collect_config_issues()
    assert issues == []


def test_duplicate_target_warning_is_not_fatal(
    caplog: pytest.LogCaptureFixture,
) -> None:
    candidate = deepcopy(get_models_doc())
    rewrite = candidate["task_routing"]["sync"]["text_rewrite"]
    rewrite["fallback"] = dict(rewrite["primary"])
    assert collect_config_issues(models_doc=candidate) == []
    assert (
        "Duplicate primary and fallback at task_routing.sync.text_rewrite"
        in caplog.text
    )


def test_model_defaults_match_their_registry_family() -> None:
    candidate = deepcopy(get_models_doc())
    candidate["models"]["llm"]["production"] = "qwen3-vl-8b"
    assert collect_config_issues(models_doc=candidate) == [
        "models.llm.production: expected a registered llm model"
    ]


@pytest.mark.parametrize(
    ("task", "value"), [("text_rewrite", True), ("chat_completions", "true")]
)
def test_only_chat_can_enable_streaming(task: str, value: object) -> None:
    candidate = deepcopy(get_models_doc())
    candidate["task_routing"]["sync"][task]["stream"] = value
    assert collect_config_issues(models_doc=candidate) == [
        f"task_routing.sync.{task}.stream: unsupported streaming capability"
    ]


@pytest.mark.parametrize("missing", [True, False])
def test_gpu_routing_must_identify_a_single_group(missing: bool) -> None:
    candidate = deepcopy(get_models_doc())
    groups = candidate["gpu_mutex_groups"]
    if missing:
        groups["A"].remove("llm-service")
    else:
        groups["light"].append("llm-service")
    assert collect_config_issues(models_doc=candidate) == [
        "providers.local_llm: expected exactly one GPU mutex group"
    ]


def test_services_contain_no_registered_model_names() -> None:
    names = {
        str(name)
        for key, entry in load_models_bundle(config_dir=CONFIG_DIR)["registry"].items()
        for name in (key, entry.get("ollama_tag"), entry.get("ollama_model"))
        if name
    }
    assert "qwen3-30b-a3b" in names and "qwen3:30b-a3b" in names
    sources = [
        path
        for folder in ("packages", "workers", "apps")
        for pattern in ("*.py", "*.rs")
        for path in (CONFIG_DIR.parent / folder).rglob(pattern)
        if not {"tests", ".venv", "build", "target"} & set(path.parts)
    ]
    assert len(sources) > 50
    found = [
        f"{path.name}: {name}"
        for path in sources
        for name in names
        if f'"{name}"' in path.read_text(encoding="utf-8")
    ]
    assert not found, found
