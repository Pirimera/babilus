#!/usr/bin/env python3
"""Build and execute registry-driven install plans for tools/models/install-model.sh."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from load_registry import registry_meta, repo_root_from

InstallAction = Literal[
    "skip",
    "ollama_pull",
    "hf_download",
    "write_file",
    "lora_placeholder",
    "lora_copy_local",
]

FAMILY_TO_TYPE = {
    "llm": "llm",
    "vlm": "vlm",
    "ocr": "ocr",
    "image_gen": "image_gen",
    "tts": "tts",
    "face": "face",
}


@dataclass
class InstallStep:
    action: InstallAction
    dest: str = ""
    repo_id: str = ""
    ollama_tag: str = ""
    content: str = ""
    lora_name: str = ""
    optional: bool = False


@dataclass
class InstallPlan:
    model_id: str
    family: str
    model_type: str
    skip: bool = False
    steps: list[InstallStep] = field(default_factory=list)
    error: str = ""


def _is_truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes"}
    return False


def _data_dest(model_type: str, model_id: str, suffix: str = "") -> str:
    base = f"{model_type}/{model_id}"
    if suffix:
        return f"{base}/{suffix}".rstrip("/")
    return base


def build_install_plan(model_id: str, repo_root: Path, *, model_type: str | None = None) -> InstallPlan:
    meta = registry_meta(model_id, repo_root)
    if not meta:
        return InstallPlan(
            model_id=model_id,
            family="",
            model_type=model_type or "",
            error=f"unknown registry model: {model_id}",
        )

    family = str(meta.get("family", "")).strip()
    expected_type = FAMILY_TO_TYPE.get(family, family)
    resolved_type = model_type or expected_type
    if model_type and model_type != expected_type:
        return InstallPlan(
            model_id=model_id,
            family=family,
            model_type=resolved_type,
            error=f"model type '{model_type}' does not match registry family '{family}'",
        )

    if _is_truthy(meta.get("install_skip")):
        return InstallPlan(model_id=model_id, family=family, model_type=resolved_type, skip=True)

    steps: list[InstallStep] = []
    serving_stack = str(meta.get("serving_stack", "")).strip().lower()
    huggingface = meta.get("huggingface")
    hf_repo = huggingface.strip() if isinstance(huggingface, str) and huggingface.strip() else ""
    ollama_tag = meta.get("ollama_tag")
    ollama_tag = ollama_tag.strip() if isinstance(ollama_tag, str) and ollama_tag.strip() else ""

    if family == "face":
        embedder = meta.get("embedder")
        if not isinstance(embedder, str) or not embedder.strip():
            return InstallPlan(
                model_id=model_id,
                family=family,
                model_type=resolved_type,
                error=f"face model '{model_id}' missing embedder in registry",
            )
        steps.append(
            InstallStep(
                action="hf_download",
                repo_id=embedder.strip(),
                dest=_data_dest(resolved_type, model_id, "embedder"),
            ),
        )
        steps.append(
            InstallStep(
                action="write_file",
                dest=_data_dest(resolved_type, model_id, "detector.txt"),
                content="yunet (OpenCV) — no separate download",
            ),
        )
        return InstallPlan(model_id=model_id, family=family, model_type=resolved_type, steps=steps)

    base = meta.get("base")
    lora = meta.get("lora")
    if isinstance(base, str) and base.strip():
        steps.append(
            InstallStep(
                action="hf_download",
                repo_id=base.strip(),
                dest=_data_dest(resolved_type, model_id, "base"),
            ),
        )
        if isinstance(lora, str) and lora.strip():
            lora_name = lora.strip()
            steps.append(
                InstallStep(
                    action="lora_copy_local",
                    dest=_data_dest(resolved_type, model_id, "lora"),
                    lora_name=lora_name,
                ),
            )
            steps.append(
                InstallStep(
                    action="lora_placeholder",
                    dest=_data_dest(resolved_type, model_id, "lora"),
                    lora_name=lora_name,
                    optional=True,
                ),
            )
        return InstallPlan(model_id=model_id, family=family, model_type=resolved_type, steps=steps)

    if family in {"llm", "vlm"}:
        vllm_only = serving_stack == "vllm" and not ollama_tag
        if vllm_only:
            if not hf_repo:
                return InstallPlan(
                    model_id=model_id,
                    family=family,
                    model_type=resolved_type,
                    error=f"vLLM model '{model_id}' missing huggingface repo in registry",
                )
            steps.append(
                InstallStep(
                    action="hf_download",
                    repo_id=hf_repo,
                    dest=_data_dest(resolved_type, model_id),
                ),
            )
            return InstallPlan(model_id=model_id, family=family, model_type=resolved_type, steps=steps)

        if ollama_tag:
            steps.append(InstallStep(action="ollama_pull", ollama_tag=ollama_tag))
            if hf_repo:
                steps.append(
                    InstallStep(
                        action="hf_download",
                        repo_id=hf_repo,
                        dest=_data_dest(resolved_type, model_id),
                        optional=True,
                    ),
                )
            return InstallPlan(model_id=model_id, family=family, model_type=resolved_type, steps=steps)

        if hf_repo:
            steps.append(
                InstallStep(
                    action="hf_download",
                    repo_id=hf_repo,
                    dest=_data_dest(resolved_type, model_id),
                ),
            )
            return InstallPlan(model_id=model_id, family=family, model_type=resolved_type, steps=steps)

        return InstallPlan(
            model_id=model_id,
            family=family,
            model_type=resolved_type,
            error=f"llm/vlm model '{model_id}' needs ollama_tag or huggingface in registry",
        )

    if hf_repo:
        steps.append(
            InstallStep(
                action="hf_download",
                repo_id=hf_repo,
                dest=_data_dest(resolved_type, model_id),
            ),
        )
        return InstallPlan(model_id=model_id, family=family, model_type=resolved_type, steps=steps)

    return InstallPlan(
        model_id=model_id,
        family=family,
        model_type=resolved_type,
        error=f"no install metadata (huggingface/base/embedder) for '{model_id}'",
    )


def _load_hf_token(repo_root: Path) -> None:
    if os.environ.get("HF_TOKEN"):
        return
    env_path = repo_root / ".env"
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or not line.startswith("HF_TOKEN="):
            continue
        _, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        if value:
            os.environ["HF_TOKEN"] = value
            return


def _ensure_hf_hub(repo_root: Path) -> Path:
    venv = repo_root / "tools" / ".venv-hf"
    python = venv / "bin" / "python"
    if python.is_file():
        result = subprocess.run(
            [str(python), "-c", "import huggingface_hub"],
            capture_output=True,
            check=False,
        )
        if result.returncode == 0:
            return python
    print(f"==> Creating HuggingFace venv at {venv}")
    subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
    subprocess.run(
        [str(venv / "bin" / "pip"), "install", "-q", "huggingface_hub>=0.26.0"],
        check=True,
    )
    return python


def _hf_download(repo_id: str, dest: Path, repo_root: Path) -> None:
    _load_hf_token(repo_root)
    python = _ensure_hf_hub(repo_root)
    dest.mkdir(parents=True, exist_ok=True)
    print(f"==> HuggingFace: {repo_id} → {dest}")
    script = (
        "import os\n"
        "from huggingface_hub import snapshot_download\n"
        "snapshot_download("
        f"repo_id={repo_id!r}, local_dir={str(dest)!r}, "
        "token=os.environ.get('HF_TOKEN') or None)"
    )
    env = os.environ.copy()
    subprocess.run([str(python), "-c", script], check=True, env=env)


def _ollama_has_model(tag: str, container: str) -> bool:
    result = subprocess.run(
        ["docker", "exec", container, "ollama", "list"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return False
    lines = result.stdout.splitlines()[1:]
    return any(line.split()[0] == tag for line in lines if line.strip())


def _ollama_pull(tag: str, container: str) -> bool:
    print(f"==> Ollama pull: {tag}")
    result = subprocess.run(
        ["docker", "exec", container, "ollama", "pull", tag],
        check=False,
    )
    return result.returncode == 0


def execute_install_plan(
    plan: InstallPlan,
    *,
    repo_root: Path,
    data_root: Path,
    ollama_container: str,
) -> None:
    if plan.error:
        raise SystemExit(plan.error)
    if plan.skip:
        print(f"==> Skipping {plan.model_id} (install_skip in registry)")
        return

    lora_installed = False
    for step in plan.steps:
        if step.action == "ollama_pull":
            tag = step.ollama_tag
            if _ollama_has_model(tag, ollama_container):
                print(f"==> Already in Ollama: {tag}")
                continue
            if _ollama_pull(tag, ollama_container):
                continue
            if not any(s.action == "hf_download" and s.optional for s in plan.steps):
                raise SystemExit(f"ERROR: Ollama pull failed for {tag} and no HuggingFace fallback")
            print(f"==> Ollama pull failed; will try HuggingFace fallback")
            continue

        if step.action == "hf_download":
            if step.optional:
                prior_ollama = next((s for s in plan.steps if s.action == "ollama_pull"), None)
                if prior_ollama and _ollama_has_model(prior_ollama.ollama_tag, ollama_container):
                    continue
            _hf_download(step.repo_id, data_root / step.dest, repo_root)
            continue

        if step.action == "write_file":
            path = data_root / step.dest
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(step.content + "\n", encoding="utf-8")
            continue

        if step.action == "lora_copy_local":
            local = repo_root / "data" / "models" / "image_gen" / "loras" / step.lora_name
            dest = data_root / step.dest
            if local.is_dir():
                print(f"==> Using local LoRA: {local}")
                dest.mkdir(parents=True, exist_ok=True)
                for item in local.iterdir():
                    target = dest / item.name
                    if item.is_dir():
                        shutil.copytree(item, target, dirs_exist_ok=True)
                    else:
                        shutil.copy2(item, target)
                lora_installed = True
            continue

        if step.action == "lora_placeholder":
            if lora_installed:
                continue
            dest = data_root / step.dest
            dest.mkdir(parents=True, exist_ok=True)
            readme = dest / "README.txt"
            readme.write_text(
                f"LoRA weights '{step.lora_name}' are not on HuggingFace.\n"
                "Place trained LoRA files here after fine-tune "
                "(training.editorial_image in config/models/training.yaml).\n",
                encoding="utf-8",
            )
            print(f"==> LoRA placeholder created at {dest} (weights not on HuggingFace)")
            continue

        raise SystemExit(f"unsupported install step action: {step.action}")


def main(argv: list[str] | None = None) -> int:
    args = list(argv or sys.argv[1:])
    if not args:
        print(
            "usage: model_install_plan.py plan MODEL_ID [REPO_ROOT] [MODEL_TYPE]",
            file=sys.stderr,
        )
        print(
            "       model_install_plan.py install MODEL_TYPE MODEL_ID REPO_ROOT DATA_ROOT [OLLAMA_CONTAINER]",
            file=sys.stderr,
        )
        return 2

    command = args.pop(0)
    if command == "plan":
        if not args:
            print("usage: model_install_plan.py plan MODEL_ID [REPO_ROOT] [MODEL_TYPE]", file=sys.stderr)
            return 2
        model_id = args[0]
        repo_root = repo_root_from(args[1] if len(args) > 1 else None)
        model_type = args[2] if len(args) > 2 else None
        plan = build_install_plan(model_id, repo_root, model_type=model_type)
        print(json.dumps(asdict(plan), indent=2))
        return 1 if plan.error else 0

    if command == "install":
        if len(args) < 4:
            print(
                "usage: model_install_plan.py install MODEL_TYPE MODEL_ID REPO_ROOT DATA_ROOT "
                "[OLLAMA_CONTAINER]",
                file=sys.stderr,
            )
            return 2
        model_type, model_id, repo_root_raw, data_root_raw, *rest = args
        repo_root = Path(repo_root_raw).resolve()
        data_root = Path(data_root_raw).resolve()
        ollama_container = rest[0] if rest else os.environ.get("OLLAMA_CONTAINER", "deploy-ollama-1")
        plan = build_install_plan(model_id, repo_root, model_type=model_type)
        execute_install_plan(
            plan,
            repo_root=repo_root,
            data_root=data_root,
            ollama_container=ollama_container,
        )
        print(f"==> Done: {plan.model_type}/{plan.model_id}")
        return 0

    # Back-compat: bare MODEL_ID prints plan JSON
    model_id = command
    repo_root = repo_root_from(args[0] if args else None)
    model_type = args[1] if len(args) > 1 else None
    plan = build_install_plan(model_id, repo_root, model_type=model_type)
    print(json.dumps(asdict(plan), indent=2))
    return 1 if plan.error else 0


if __name__ == "__main__":
    raise SystemExit(main())
