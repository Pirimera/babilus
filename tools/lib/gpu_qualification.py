"""Dedicated NVIDIA hardware rehearsal, separate from every installed Compose project."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import socket
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any

from tools.lib import deployment as dp
from tools.lib.deployment import ReleaseError

UUID = r"GPU-[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
GPU_QUERY = "uuid,name,memory.total,driver_version,mig.mode.current"
PROJECT_PREFIX = "babilus-qualify-"


def inventory(spec: dp.Candidate, text: str) -> tuple[list[str], str, list[int]]:
    ids = []
    memory = []
    drivers = set()
    for row in text.splitlines():
        identifier, name, total, driver, mig = (
            field.strip() for field in row.split(",")
        )
        # Allow board variants but never match A10G, laptop GPUs or virtual slices.
        product = spec.product
        if product in ("A100", "H100"):
            product += r"(?:[- ](?:SXM[0-9]*|PCIe))?(?:[- ]80GB(?: HBM[23]e?)?)?"
        if not (
            re.fullmatch(UUID, identifier)
            and re.fullmatch("NVIDIA " + product, name, re.IGNORECASE)
            and re.fullmatch(r"\d+(?:\.\d+){1,3}", driver)
            and mig in ("Disabled", "[N/A]", "N/A", "[Not Supported]")
            # Allow reserved device memory. Admission still requires full model residency.
            and 90 * spec.memory_gb * 1024
            <= 100 * int(total)
            <= 105 * spec.memory_gb * 1024
        ):
            raise ReleaseError("Unexpected NVIDIA model, memory or driver")
        ids.append(identifier)
        drivers.add(driver)
        memory.append(int(total))
    if len(ids) != spec.count or len(set(ids)) != spec.count or len(drivers) != 1:
        raise ReleaseError("Expected exclusive access to the entire matching GPU set")
    return ids, drivers.pop(), memory


def placement(ids: list[str], top: str, rows: str) -> list[int]:
    # Docker top and host nvidia-smi both report host PIDs.
    pids = {line.strip() for line in top.splitlines() if line.strip().isdigit()}
    used = dict.fromkeys(ids, 0)
    for row in rows.splitlines():
        gpu, pid, mib = (v.strip() for v in row.split(","))
        if gpu not in used or pid not in pids or not mib.isdigit():
            raise ReleaseError("Unexpected compute process or device")
        used[gpu] += int(mib)
    if not all(used.values()):
        raise ReleaseError("Missing per-device engine allocation")
    return list(used.values())


def verify_store(models: Path, tag: str, digest: str) -> set[Path]:
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise ReleaseError("Expected approved model manifest SHA-256")
    if (
        not models.is_absolute()
        or models.resolve(strict=True) != models
        or "$" in str(models)
    ):
        raise ReleaseError("Expected a direct absolute model store path")
    directory = models / "manifests/registry.ollama.ai/library"
    manifest = directory.joinpath(*tag.split(":"))
    if (
        manifest.resolve(strict=True) != manifest
        or not manifest.is_file()
        or manifest.stat().st_size > 1048576
        or set(models.iterdir()) != {models / "manifests", models / "blobs"}
    ):
        raise ReleaseError("Expected an isolated Ollama model store")
    raw = manifest.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ReleaseError("Model manifest digest mismatch")
    description = json.loads(raw)
    if not description["layers"] or not isinstance(description["layers"], list):
        raise ReleaseError("Missing model layers")
    verified = {manifest}
    for entry in (description["config"], *description["layers"]):
        if not re.fullmatch(dp.DIGEST, entry["digest"]):
            raise ReleaseError("Invalid model blob digest")
        blob = models / "blobs" / entry["digest"].replace(":", "-")
        if (
            blob.resolve(strict=True) != blob
            or not blob.is_file()
            or blob.stat().st_size != entry["size"]
        ):
            raise ReleaseError("Unexpected model blob")
        with blob.open("rb") as data:
            if (
                "sha256:" + hashlib.file_digest(data, "sha256").hexdigest()
                != entry["digest"]
            ):
                raise ReleaseError("Model blob digest mismatch")
        verified.add(blob)
    return verified


def compose_spec(plan: dp.Plan, ids: list[str], models: Path) -> dict[str, Any]:
    if (
        not plan.profile.qualification
        or not plan.model
        or len(ids) != plan.gpu["ollama"]
        or len(set(ids)) != len(ids)
        or not all(re.fullmatch(UUID, id_) for id_ in ids)
        or set(plan.images) != {"llm-service", "ollama"}
        or not all(
            pin and re.search("@" + dp.DIGEST + "$", pin)
            for pin in plan.images.values()
        )
    ):
        raise ReleaseError("Incomplete GPU rehearsal plan")
    base = {
        "platform": plan.profile.platform,
        "pull_policy": "never",
        "networks": ["isolated"],
        "cap_drop": ["ALL"],
        "security_opt": ["no-new-privileges:true"],
        "restart": "no",
    }
    devices = [{"driver": "nvidia", "device_ids": ids, "capabilities": ["gpu"]}]
    return {
        "networks": {"isolated": {"internal": True}},
        "services": {
            "ollama": {
                **base,
                "image": plan.images["ollama"],
                "environment": {
                    "OLLAMA_MODELS": "/models",
                    "OLLAMA_NUM_PARALLEL": "2",
                    "OLLAMA_NO_CLOUD": "true",
                    "OLLAMA_NOPRUNE": "true",
                    "OLLAMA_SCHED_SPREAD": str(len(ids) > 1).lower(),
                },
                "volumes": [
                    {
                        "type": "bind",
                        "source": str(models),
                        "target": "/models",
                        "read_only": True,
                        "bind": {"create_host_path": False},
                    }
                ],
                "deploy": {"resources": {"reservations": {"devices": devices}}},
            },
            "llm-service": {
                **base,
                "image": plan.images["llm-service"],
                "environment": {
                    "OLLAMA_URL": "http://ollama:11434",
                    "LLM_MOCK": "false",
                    "LLM_ENGINE": "ollama",
                    "OLLAMA_MODEL": plan.model,
                    "OLLAMA_TIMEOUT": "180",
                },
                "healthcheck": {
                    "test": [
                        "CMD",
                        "python",
                        "-c",
                        "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8010/health')",
                    ],
                    "interval": "2s",
                    "timeout": "5s",
                    "retries": 20,
                },
            },
        },
    }


def validate(rendered: dict[str, Any], spec: dict[str, Any]) -> None:
    network = rendered["networks"]["isolated"]
    if (
        network.get("internal") is not True
        or network.get("external")
        or rendered["services"].keys() != spec["services"].keys()
    ):
        raise ReleaseError("Unexpected GPU rehearsal network or services")
    for role, expected in spec["services"].items():
        actual = rendered["services"][role]
        if (
            any(
                actual.get(k)
                for k in (
                    "ports",
                    "privileged",
                    "devices",
                    "gpus",
                    "network_mode",
                    "runtime",
                    "build",
                )
            )
            or set(actual["networks"]) != {"isolated"}
            or actual.get("deploy", {}).get("resources")
            != expected.get("deploy", {}).get("resources")
            or actual.get("deploy", {}).get("placement")
            or any(
                actual.get(k) != expected.get(k)
                for k in (
                    "image",
                    "platform",
                    "pull_policy",
                    "environment",
                    "cap_drop",
                    "security_opt",
                )
            )
        ):
            raise ReleaseError("Unsafe GPU rehearsal service or placement")
        mounts = actual.get("volumes", [])
        wanted = expected.get("volumes", [])
        if len(mounts) != len(wanted) or any(
            any(
                mount.get(k) != source[k]
                for k in ("source", "type", "target", "read_only")
            )
            for mount, source in zip(mounts, wanted, strict=True)
        ):
            raise ReleaseError("Invalid qualification weight mount")


class Session:
    def __init__(self, directory: Path, plan: dp.Plan, ids: list[str], models: Path):
        self.cwd = directory
        self.project = PROJECT_PREFIX + secrets.token_hex(12)
        self.spec = compose_spec(plan, ids, models)
        self.file = directory / "stack.json"
        self.file.write_text(json.dumps(self.spec))

    def command(self, *args: str, source: str | None = None, timeout: int = 30) -> str:
        # The site shell, Docker contexts, credentials and .env stay out of the project.
        env = {
            "HOME": str(self.cwd),
            "PATH": os.environ["PATH"],
            "LC_ALL": "C",
            "DOCKER_HOST": "unix:///var/run/docker.sock",
        }
        return subprocess.run(
            args,
            check=True,
            cwd=self.cwd,
            env=env,
            input=source,
            capture_output=True,
            text=True,
            timeout=timeout,
        ).stdout

    def compose(self, *args: str, timeout: int = 30) -> str:
        return self.command(
            "docker",
            "compose",
            "--project-name",
            self.project,
            "--env-file",
            "/dev/null",
            "-f",
            str(self.file),
            *args,
            timeout=timeout,
        )

    def check(self) -> None:
        rendered = json.loads(self.compose("config", "--format", "json"))
        validate(rendered, self.spec)

    def processes(self) -> str:
        return self.command(
            "nvidia-smi",
            "--query-compute-apps=gpu_uuid,pid,used_gpu_memory",
            "--format=csv,noheader,nounits",
        )

    def container(self, name: str) -> str:
        cid = self.compose("ps", "-q", name).strip()
        if not re.fullmatch("[0-9a-f]{64}", cid):
            raise ReleaseError("Missing or ambiguous qualification container")
        return cid

    def load(
        self, ids: list[str], command: tuple[str, ...], probe: str
    ) -> tuple[str, list[int]]:
        # A CUDA context can occupy memory even on an idle card. Require activity too.
        peaks = dict.fromkeys(ids, 0)
        with ThreadPoolExecutor(max_workers=1) as pool:
            workload = pool.submit(self.command, *command, source=probe, timeout=600)
            while True:
                rows = self.command(
                    "nvidia-smi",
                    "--query-gpu=uuid,utilization.gpu",
                    "--format=csv,noheader,nounits",
                )
                seen: set[str] = set()
                for row in rows.splitlines():
                    identifier, percent = (v.strip() for v in row.split(","))
                    if (
                        identifier not in peaks
                        or identifier in seen
                        or not percent.isdigit()
                        or int(percent) > 100
                    ):
                        raise ReleaseError("Invalid GPU activity sample")
                    seen.add(identifier)
                    peaks[identifier] = max(peaks[identifier], int(percent))
                if seen != peaks.keys():
                    raise ReleaseError("Missing GPU activity sample")
                if workload.done():
                    break
                wait([workload], timeout=0.2)
            raw = workload.result()
        if not all(peaks.values()):
            raise ReleaseError("No measured load on one or more assigned GPUs")
        return raw, list(peaks.values())

    def run(
        self, plan: dp.Plan, ids: list[str], probe: str, digest: str, quantization: str
    ) -> dict[str, Any]:
        candidate = dp.CANDIDATES[plan.profile.device]
        self.check()
        if self.processes().strip():
            raise ReleaseError("GPU already occupied")
        metrics = {}
        phase = "startup"
        try:
            self.compose(
                "up",
                "--wait",
                "--wait-timeout",
                "90",
                "--no-build",
                "--pull",
                "never",
                timeout=120,
            )
            worker = self.container("llm-service")
            engine = self.container("ollama")
            for phase in ("warmup", "load", "restart"):
                if phase == "restart":
                    inspect = (
                        "docker",
                        "inspect",
                        "--format",
                        "{{.State.StartedAt}}",
                        engine,
                    )
                    before = self.command(*inspect).strip()
                    self.compose("restart", "ollama", timeout=90)
                    after = self.command(*inspect).strip()
                    if not before or not after or before == after:
                        raise ReleaseError("No evidence of an engine restart")
                visible = self.command(
                    "docker",
                    "exec",
                    engine,
                    "nvidia-smi",
                    "--query-gpu=uuid",
                    "--format=csv,noheader",
                )
                if sorted(visible.splitlines()) != sorted(ids):
                    raise ReleaseError("Container GPU visibility mismatch")
                command = (
                    "docker",
                    "exec",
                    "-i",
                    worker,
                    "python",
                    "-I",
                    "-",
                    phase,
                    candidate.model,
                    str(plan.model),
                    digest,
                    quantization,
                )
                if phase == "load":
                    raw, peaks = self.load(ids, command, probe)
                else:
                    raw = self.command(*command, source=probe, timeout=240)
                result = json.loads(raw)
                fields = (
                    {
                        "parallel_tokens",
                        "overlap_ns",
                        "parallel_ms",
                        "after_disconnect_ms",
                        "vram_bytes",
                    }
                    if phase == "load"
                    else {"inference_ms", "vram_bytes"}
                )
                if (
                    not isinstance(result, dict)
                    or result.keys() != fields
                    or any(type(n) is not int or n < 0 for n in result.values())
                    or not result.get("vram_bytes")
                    or (
                        phase == "load"
                        and (not result["overlap_ns"] or result["parallel_tokens"] < 4)
                    )
                ):
                    raise ReleaseError("Invalid GPU probe observations")
                processes = self.command("docker", "top", engine, "-eo", "pid")
                result["gpu_allocated_mib"] = placement(
                    ids, processes, self.processes()
                )
                if phase == "load":
                    result["gpu_peak_utilization_percent"] = peaks
                metrics[phase] = result
        except (OSError, subprocess.SubprocessError) as exc:
            raise ReleaseError(f"GPU qualification failed during {phase}") from exc
        finally:
            try:
                self.compose("down", "--timeout", "20", timeout=90)
            except (OSError, subprocess.SubprocessError) as exc:
                raise ReleaseError(
                    f"Inspect unfinished qualification project {self.project}"
                ) from exc
        return metrics


def check(plan: dp.Plan) -> None:
    # Placeholder IDs never reach a daemon. Compose config validates the same graph.
    ids = [f"GPU-00000000-0000-0000-0000-{n:012d}" for n in range(plan.gpu["ollama"])]
    with tempfile.TemporaryDirectory() as tmp:
        Session(Path(tmp), plan, ids, Path("/models")).check()


def evaluate(files: dict[str, bytes], args: argparse.Namespace) -> dict[str, Any]:
    from tools.lib import release

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name in (
            "config/devices/profiles.yaml",
            "config/models/registry.yaml",
            "deploy/compose/inference.yaml",
        ):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(files[name])
        pins = release.parse_manifest(files["release.env"].decode())
        profile = dp.qualification_profile(args.device)
        plan = dp.resolve(root, profile, pins)
        if (
            plan.images["ollama"]
            != json.loads(files["portable.json"])["images"]["ollama"]
        ):
            raise ReleaseError("Inconsistent signed engine identity")
        report = plan.summary(pins["SOURCE_COMMIT"])
        if args.action == "check-gpu":
            check(plan)
            return report
        if dp.host_platform() != profile.platform:
            raise ReleaseError("GPU qualification requires a native Linux AMD64 host")
        if not re.fullmatch(r"[A-Z0-9_]{2,24}", args.quantization):
            raise ReleaseError("Invalid quantization label")
        verify_store(args.models, str(plan.model), args.model_sha256)
        with socket.socket(socket.AF_UNIX) as lock:
            lock.bind("\0babilus-nvidia-qualification")
            inventory_text = subprocess.run(
                [
                    "nvidia-smi",
                    "--query-gpu=" + GPU_QUERY,
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=15,
                check=True,
            ).stdout
            ids, driver, memory = inventory(dp.CANDIDATES[args.device], inventory_text)
            session = Session(root, plan, ids, args.models)
            cuda = re.search(
                r"CUDA Version:\s*([0-9]+\.[0-9]+)\b", session.command("nvidia-smi")
            )
            if not cuda:
                raise ReleaseError("Unable to identify driver CUDA compatibility")
            results = session.run(
                plan,
                ids,
                files["tools/diagnostics/gpu_probe.py"].decode(),
                args.model_sha256,
                args.quantization,
            )
        return {
            **report,
            "driver": driver,
            "driver_cuda_max": cuda[1],
            "memory_mib": memory,
            "model_sha256": args.model_sha256,
            "quantization": args.quantization,
            "results": results,
            "production_approval": "not_assessed",
        }
