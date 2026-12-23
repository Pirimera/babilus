"""Validate platform, device and tenant routing against the same catalogs."""

from __future__ import annotations

import logging
import os
from copy import deepcopy
from pathlib import Path
from typing import Any

from babilus_shared.config_loader import load_config_yaml
from babilus_shared.models_bundle import load_models_bundle
from babilus_shared.prompt_loader import (
    PromptCatalogMigrationRequired,
    prompt_catalog_path,
)

CONFIG_DIR = Path(
    os.getenv("BABILUS_CONFIG_DIR", Path(__file__).resolve().parents[2] / "config")
)

TEXT_TASKS = frozenset(
    {
        "text_rewrite",
        "text_summarize",
        "text_generate",
        "text_translate",
        "chat_completions",
        "content_enrich",
    }
)

HEAVY_GROUPS = ("A", "B", "C")


def worker_mutex_group(groups: object, service: str) -> str:
    """Missing or ambiguous heavy/light declarations must never bypass admission."""
    if isinstance(groups, dict):
        matches = [
            group
            for group, members in groups.items()
            if isinstance(members, list) and service in members
        ]
        if len(matches) == 1 and matches[0] in (*HEAVY_GROUPS, "light"):
            return str(matches[0])
    return "unknown"


def gpu_assignments(profile: dict[str, Any]) -> dict[str, int]:
    """Translate logical worker groups to physical ordinals shared by both roles."""
    gpu = profile.get("gpu")
    mutex = profile.get("gpu_mutex")
    if not isinstance(gpu, dict) or not isinstance(mutex, dict):
        raise TypeError("Missing GPU profile")
    count, mode = gpu.get("count"), mutex.get("mode")
    if type(count) is not int or count < 0:
        raise ValueError("Invalid GPU count")
    if mode == "none" and count == 0:
        return {}
    if mode == "single_heavy" and count == 1:
        return dict.fromkeys(HEAVY_GROUPS, 0)
    if mode != "multi_gpu" or count < 2:
        raise ValueError("GPU mutex mode does not match device count")

    devices = mutex.get("device_by_group")
    if not isinstance(devices, dict) or set(devices) != set(HEAVY_GROUPS):
        raise ValueError("Set physical GPU ordinals for all heavy groups")
    if any(
        type(ordinal) is not int or not 0 <= ordinal < count
        for ordinal in devices.values()
    ):
        raise ValueError("Invalid physical GPU ordinal")
    return dict(devices)


def local_provider_for(capability: str, providers: dict[str, Any]) -> str | None:
    """Local capabilities must identify exactly one worker."""
    matches = [
        name
        for name, definition in providers.items()
        if isinstance(definition, dict)
        and definition.get("tier") == "local"
        and isinstance(definition.get("capabilities"), list)
        and capability in definition["capabilities"]
    ]
    return matches[0] if len(matches) == 1 else None


_WORKER_SERVICE_URLS: dict[str, str] = {
    "llm-service": "llm_service_url",
    "vlm-service": "vlm_service_url",
    "face-service": "face_service_url",
    "ocr-service": "ocr_service_url",
    "image-gen-service": "image_gen_service_url",
    "tts-service": "tts_service_url",
    "video-service": "video_service_url",
    "transform-service": "transform_service_url",
}


def known_worker_service(service: object) -> bool:
    return isinstance(service, str) and service in _WORKER_SERVICE_URLS


logger = logging.getLogger(__name__)

_VISION = {"labels": "vlm", "moderation": "vlm", "faces": "face", "text": "ocr"}
_PIPELINES = {
    "vision_analyze": _VISION,
    "recognize": _VISION,
    "video_keyframe": {"extract": "ffmpeg", "analyze": "vlm"},
}
_MODEL_TASKS = {"image_generate": "image_gen", "voice_clone": "tts"}


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


class _Validation:
    def __init__(self, models: dict[str, Any], catalog: dict[str, Any]) -> None:
        self.registry = _mapping(models.get("registry"))
        self.providers = _mapping(catalog.get("providers"))
        self.issues: list[str] = []

    def model(self, name: Any, family: str, path: str) -> None:
        if (
            not isinstance(name, str)
            or _mapping(self.registry.get(name)).get("family") != family
        ):
            self.issues.append(f"{path}: expected a registered {family} model")

    def slot(self, task: str, slot: Any, path: str) -> None:
        if not isinstance(slot, dict) or slot.keys() - {"tier", "provider", "model"}:
            self.issues.append(f"{path}: invalid route slot")
            return
        model = slot.get("model")
        provider = slot.get("provider")
        if slot.get("tier") == "local" and task != "vision_analyze":
            target = local_provider_for(task, self.providers)
            expected = "local_llm"
            if target != expected or provider not in (None, expected):
                self.issues.append(f"{path}: unsupported local provider")
            self.model(model, "llm", path)
            return

        if (
            slot.get("tier") != "cloud"
            or not isinstance(provider, str)
            or not isinstance(model, str)
        ):
            self.issues.append(f"{path}: invalid tier, provider or model")
            return
        definition = _mapping(self.providers.get(provider))
        allowed = _mapping(_mapping(definition.get("models")).get(model)).get("use")
        capabilities = definition.get("capabilities")
        required = {"labels", "moderation"} if task == "vision_analyze" else {task}
        if (
            definition.get("tier") != "cloud"
            or not definition.get("base_url")
            or not str(definition.get("api_key_env", "")).endswith("_API_KEY")
            or not isinstance(allowed, list)
            or not isinstance(capabilities, list)
            or not all(name in allowed and name in capabilities for name in required)
        ):
            self.issues.append(f"{path}: provider and model must support {task}")

    def route(
        self, task: str, cfg: dict[str, Any], path: str, *, override: bool = False
    ) -> None:
        if override:
            if cfg.keys() - {"primary", "fallback", "max_ms"}:
                self.issues.append(f"{path}: unknown override field")
            if "primary" in cfg and cfg["primary"] is None:
                self.issues.append(f"{path}: primary cannot be null")
        elif task in TEXT_TASKS:
            if cfg.get("primary") is None:
                self.issues.append(f"{path}: primary is required")
            elif cfg.get("primary") == cfg.get("fallback"):
                logger.warning(
                    "Duplicate primary and fallback at %s. Only one attempt will run.",
                    path,
                )
        ms_field = "max_ms" if override else "default_max_ms"
        if ms_field in cfg and (type(cfg[ms_field]) is not int or cfg[ms_field] <= 0):
            self.issues.append(f"{path}.{ms_field}: expected a positive integer")
        for name in ("primary", "fallback"):
            if cfg.get(name) is None:
                continue
            if task not in TEXT_TASKS and (task, name) != (
                "vision_analyze",
                "fallback",
            ):
                self.issues.append(f"{path}.{name}: unsupported slot")
            else:
                self.slot(task, cfg[name], f"{path}.{name}")

    def platform_task(self, task: str, cfg: dict[str, Any], path: str) -> None:
        self.route(task, cfg, path)
        stream = cfg.get("stream", False)
        if not isinstance(stream, bool) or (stream and task != "chat_completions"):
            self.issues.append(f"{path}.stream: unsupported streaming capability")
        for field in ("model", "quality_override"):
            if cfg.get(field) is None:
                continue
            if task not in _MODEL_TASKS or (
                field == "quality_override" and task != "image_generate"
            ):
                self.issues.append(f"{path}.{field}: unsupported model field")
            else:
                self.model(cfg[field], _MODEL_TASKS[task], f"{path}.{field}")
        if task in _MODEL_TASKS and not cfg.get("model"):
            self.issues.append(f"{path}: model is required")

        pipeline = cfg.get("pipeline")
        if task not in _PIPELINES:
            if isinstance(pipeline, dict):
                self.issues.append(f"{path}: unexpected pipeline")
            return
        expected = _PIPELINES[task]
        if not isinstance(pipeline, dict) or pipeline.keys() != expected.keys():
            self.issues.append(f"{path}: invalid pipeline steps")
            return
        for step, family in expected.items():
            if family == "ffmpeg":
                if pipeline[step] != "ffmpeg":
                    self.issues.append(f"{path}: expected ffmpeg")
                continue
            self.model(pipeline[step], family, f"{path}.pipeline.{step}")
            if task == "vision_analyze" and not local_provider_for(
                step, self.providers
            ):
                self.issues.append(f"{path}.{step}: expected a single local worker")

    def profile(self, name: str, cfg: dict[str, Any]) -> None:
        prefix = f"device-profiles.{name}"
        try:
            gpu_assignments(cfg)
        except (TypeError, ValueError) as exc:
            self.issues.append(f"{prefix}.gpu_mutex: {exc}")
        for key, model in _mapping(cfg.get("models")).items():
            if model is not None:
                family = {"llm_fast": "llm", "image_gen_quality": "image_gen"}.get(
                    key, key
                )
                self.model(model, family, f"{prefix}.models.{key}")
        if "text_routing" in cfg:
            for task in sorted(TEXT_TASKS):
                self.route(
                    task,
                    _mapping(cfg["text_routing"]),
                    f"{prefix}.text_routing",
                    override=True,
                )


def _extend(
    models: dict[str, Any], catalog: dict[str, Any], profiles: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Apply site additions from routing.yaml like the gateway does."""
    catalog, profiles = deepcopy(catalog), deepcopy(profiles)
    for provider, added in _mapping(models.get("cloud_models")).items():
        spec = _mapping(_mapping(catalog.get("providers")).get(provider))
        if spec.get("tier") != "cloud":
            continue
        known = spec.setdefault("models", {})
        for model, entry in _mapping(added).items():
            uses = known.setdefault(model, {}).setdefault("use", [])
            uses.extend(t for t in _mapping(entry).get("use", []) if t not in uses)
    for name, slots in _mapping(models.get("device_text_routing")).items():
        device = _mapping(_mapping(profiles.get("profiles")).get(name))
        route = _mapping(device.get("text_routing"))
        for slot, value in _mapping(slots).items():
            if _mapping(route.get(slot)).get("tier") == "cloud":
                route[slot] = value
    return catalog, profiles


def collect_config_issues(*, models_doc: dict[str, Any] | None = None) -> list[str]:
    """Validate candidate snapshots against disk, without exposing them to readers."""
    use_cache = models_doc is None
    models = (
        load_models_bundle(config_dir=CONFIG_DIR) if models_doc is None else models_doc
    )
    catalog = load_config_yaml(
        "providers.yaml", config_dir=CONFIG_DIR, use_cache=use_cache
    )
    profiles = load_config_yaml(
        "device-profiles.yaml", config_dir=CONFIG_DIR, use_cache=use_cache
    )
    catalog, profiles = _extend(models, catalog, profiles)
    checks = _Validation(models, catalog)
    try:
        prompt_catalog_path(config_dir=CONFIG_DIR)
    except PromptCatalogMigrationRequired:
        checks.issues.append(
            "Migrate split prompts with tools/dev/migrate-prompt-catalog.py"
        )
    for name, provider_cfg in checks.providers.items():
        definition = _mapping(provider_cfg)
        if definition.get("tier") == "local":
            service = definition.get("worker_service")
            if not known_worker_service(service):
                checks.issues.append(f"providers.{name}: unknown worker service")
            elif (
                worker_mutex_group(models.get("gpu_mutex_groups"), str(service))
                == "unknown"
            ):
                checks.issues.append(
                    f"providers.{name}: expected exactly one GPU mutex group"
                )
        elif definition.get("tier") != "cloud":
            checks.issues.append(f"providers.{name}: invalid tier")
    for family, defaults in _mapping(models.get("models")).items():
        for key, model in _mapping(defaults).items():
            if model is not None:
                checks.model(model, family, f"models.{family}.{key}")
    routing = _mapping(models.get("task_routing"))
    for kind in ("sync", "async"):
        tasks = _mapping(routing.get(kind))
        if not tasks:
            checks.issues.append(f"task_routing.{kind}: missing routes")
        for task, cfg in tasks.items():
            if not isinstance(cfg, dict):
                checks.issues.append(f"task_routing.{kind}.{task}: invalid route")
                continue
            checks.platform_task(task, cfg, f"task_routing.{kind}.{task}")
    tts = local_provider_for("tts", checks.providers)
    if not tts or checks.providers[tts].get("default_model") != "espeak-ng":
        checks.issues.append("audio_tts: expected the local speech engine")
    for name, target in _mapping(catalog.get("job_routing")).items():
        for provider in target if isinstance(target, dict) else [target]:
            if provider == "vision_pipeline":
                continue
            if (
                not isinstance(provider, str)
                or _mapping(checks.providers.get(provider)).get("tier") != "local"
            ):
                checks.issues.append(f"job_routing.{name}: expected local provider")
    for name, profile in _mapping(profiles.get("profiles")).items():
        checks.profile(name, _mapping(profile))
    return checks.issues
