"""Resolve a release topology without reading secrets, probing hardware or running Docker."""

from __future__ import annotations

import json
import os
import platform
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

STORES = ("postgres", "valkey")
CONTROL = {role: role for role in (*STORES, "gateway", "job-consumer")}
SERVICES = {
    **CONTROL,
    "ops-console": "ops-console",
    **{
        role: f"{role}-service"
        for role in ("face", "ocr", "transform", "video", "llm", "vlm")
    },
}
PROFILES = ("core", "inference")
RUST = {"job-consumer": "consumer", "gateway": "gateway"}
DIGEST = r"sha256:[0-9a-f]{64}"
DGX = "dgx-spark-gb10"
OLLAMA_TAG = r"[A-Za-z0-9][A-Za-z0-9._-]*:[A-Za-z0-9][A-Za-z0-9._-]*"
CPU = ("cpu-cloud", "cpu-remote")
ARCHES = {"amd64": "amd64", "x86_64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
PLATFORMS = ("linux/amd64", "linux/arm64")


@dataclass(frozen=True)
class Candidate:
    product: str
    memory_gb: int
    model: str = "qwen3-30b-a3b"
    count: int = 1
    location: str = "on_prem"


# A test matrix, never a list of supported production targets.
CANDIDATES = {
    "rtx-4090-24gb": Candidate("GeForce RTX 4090", 24),
    "a100-80gb": Candidate("A100", 80, "qwen3-32b"),
    "h100-80gb": Candidate("H100", 80, "qwen3-32b"),
    "cloud-gpu-l40s-48gb": Candidate("L40S", 48, location="cloud"),
    "cloud-gpu-a10-24gb": Candidate("A10", 24, location="cloud"),
    "h100-80gb-x4": Candidate("H100", 80, count=4),
}
# Destination, source and read-only policy. Never export a site-specific bind source.
MOUNTS = {
    "postgres": {
        "/var/lib/postgresql/data": ("postgres_data", False),
        "/docker-entrypoint-initdb.d/init.sql": ("database/schema/init.sql", True),
    },
    "valkey": {"/data": ("valkey_data", False)},
    "gateway": {
        "/app/config": ("config", False),
        "/host/proc": ("/proc", True),
        "/host/sys": ("/sys", True),
        "/host/root/opt/babilus": ("/opt/babilus", True),
    },
    "job-consumer": {"/app/config": ("config", True)},
    "vlm-service": {"/app/config": ("config", True)},
    "face-service": {"/data/face": ("FACE_DATA_DIR", True)},
    "ollama": {"/root/.ollama": ("ollama_data", False)},
    "vllm-vlm": {"/models": ("vllm_vision", True)},
}


class ReleaseError(RuntimeError):
    """Safe for CLI output. Never include input values, YAML or resolved Compose data."""


def variable(role: str) -> str:
    return role.upper().replace("-", "_") + "_IMAGE"


def declared_ollama(root: Path) -> str:
    layer = (root / "deploy/compose/inference.yaml").read_text(encoding="utf-8")
    pins = [
        m.group(1)
        for m in re.finditer(
            rf"^    image: (ollama/ollama@{DIGEST})$", layer, re.MULTILINE
        )
    ]
    if len(pins) != 1:
        raise ReleaseError("Expected one immutable Ollama image")
    return pins[0]


def declared_vllm(root: Path) -> str:
    layer = (root / "deploy/compose/vision-vllm.yaml").read_text(encoding="utf-8")
    pins = re.findall(rf"^    image: (vllm/vllm-openai@{DIGEST})$", layer, re.MULTILINE)
    if len(pins) != 1:
        raise ReleaseError("Expected one immutable vLLM image")
    return str(pins[0])


def host_platform() -> str:
    arch = ARCHES.get(platform.machine().lower())
    if platform.system() != "Linux" or not arch:
        raise ReleaseError("Expected Linux AMD64 or ARM64")
    return f"linux/{arch}"


def unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ReleaseError("Duplicate JSON field")
    return result


@dataclass(frozen=True)
class Profile:
    name: str
    device: str
    platform: str
    gateway_port: int
    console_port: int | None
    offline: bool = False
    weights_sha256: str | None = None
    vision_engine: str = "ollama"
    speech: bool = False
    web_console_port: int | None = None

    @property
    def qualification(self) -> bool:
        return self.device in CANDIDATES

    @property
    def cpu(self) -> bool:
        return self.name in CPU

    @property
    def support(self) -> str:
        if self.qualification:
            return "qualification-only"
        if self.native:
            return "ci-only"
        return "release"

    def permits(self, mode: str) -> bool:
        if self.qualification:
            return mode == "check"
        if self.native or mode == "native-smoke":
            return self.native and mode == "native-smoke"
        return not (self.cpu or self.offline) or mode in {
            "check",
            "up",
            "verify-running",
        }

    @property
    def native(self) -> bool:
        return self.name == "native-smoke"

    @property
    def roles(self) -> dict[str, str]:
        if self.qualification:
            return {"llm": "llm-service"}
        console = {"console": "console"} if self.web_console_port else {}
        if not self.cpu:
            return {
                **SERVICES,
                **({"tts": "tts-service"} if self.speech else {}),
                **console,
            }
        return {
            **CONTROL,
            **({"ops-console": "ops-console"} if self.console_port else {}),
            **console,
        }

    @property
    def required(self) -> set[str]:
        engines = set() if self.cpu else {"ollama"}
        if self.vision_engine == "vllm":
            engines.add("vllm-vlm")
        return set(self.roles.values()) | engines

    @property
    def ports(self) -> dict[str, tuple[int, int]]:
        if self.qualification:
            return {}
        ports = {"gateway": (self.gateway_port, 3080)}
        if self.console_port:
            ports["ops-console"] = (self.console_port, 3090)
        if self.web_console_port:
            ports["console"] = (self.web_console_port, 3091)
        return ports

    @property
    def compose_profiles(self) -> tuple[str, ...]:
        return () if self.cpu or self.qualification else PROFILES

    def layers(self) -> list[str]:
        if self.qualification:
            return ["gpu-qualification"]
        if self.cpu:
            layers = ["control"]
            if self.console_port:
                layers.append("console")
        else:
            layers = ["prod", "inference"]
            if not self.native:
                layers.append("gpu")
            if self.offline:
                layers.append("offline-models")
            if self.vision_engine == "vllm":
                layers.append("vision-vllm")
            if self.speech:
                layers.append("speech")
        if self.web_console_port:
            layers.append("web-console")
        return layers


# A missing profile keeps the existing GB10 topology. DEVICE_PROFILE is still
# compared with the effective value of each control-plane service after rendering.
LEGACY = Profile("nvidia-single", DGX, "linux/arm64", 3080, 3090)


def profile_file(root: Path, requested: Path | None) -> Path | None:
    """A portable install binds the launcher and inventory to the site's selection."""
    if not (root / "portable.json").exists():
        return requested
    saved = root / "deployment.json"
    if requested is not None and requested.resolve() != saved.resolve():
        raise ReleaseError("A portable installation uses its saved deployment profile")
    return saved


def project_name(root: Path) -> str:
    if not (root / "portable.json").exists():
        return os.environ.get("COMPOSE_PROJECT", "deploy")
    name = (root / ".compose-project").read_text().strip()
    if (
        not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name)
        or os.environ.get("COMPOSE_PROJECT", name) != name
    ):
        raise ReleaseError("Invalid or conflicting portable Compose project")
    return name


def host_mount(root: Path) -> str:
    if (root / "portable.json").exists():
        return str((root / "data").resolve(strict=True))
    return "/opt/babilus"


def qualification_profile(device: str) -> Profile:
    candidate = CANDIDATES[device]
    name = "nvidia-single" if candidate.count == 1 else "nvidia-multi"
    return Profile(name, device, "linux/amd64", 0, None)


def read_profile(path: Path | None, *, native: bool = False) -> Profile:
    if native:
        if path is not None:
            raise ReleaseError("Native CI cannot override its profile")
        return Profile("native-smoke", "dev-local", host_platform(), 3080, 3090)
    if path is None:
        return LEGACY
    return parse_profile(
        json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_fields)
    )


def _profile_fields(data: dict[str, Any]) -> set[str]:
    required = {"version", "profile", "device_profile", "platform", "access", "offline"}
    if (
        not isinstance(data, dict)
        or not required <= data.keys()
        or data.keys()
        - required
        - {
            "gateway_port",
            "console_port",
            "purpose",
            "weights_sha256",
            "vision_engine",
            "speech",
            "web_console_port",
        }
    ):
        raise ReleaseError("Invalid deployment profile fields")
    if type(data["version"]) is not int or data["version"] != 1:
        raise ReleaseError("Unsupported deployment profile version")
    if data["access"] != "loopback" or type(data["offline"]) is not bool:
        raise ReleaseError("Expected loopback access and a boolean offline setting")
    return required


@dataclass(frozen=True)
class DemoProfile:
    """A checkout-only target. It has no Compose roles, ports or release modes."""

    platform: str
    device: str = "dev-local"


def read_demo_profile(root: Path, *, catalog_root: Path | None = None) -> DemoProfile:
    path = root / "deploy/profiles/demo.json"
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_fields)
    required = _profile_fields(data)
    if (
        data.keys() != required
        or data["profile"] != "demo"
        or data["device_profile"] != "dev-local"
        or data["platform"] != "native"
        or not data["offline"]
    ):
        raise ReleaseError("Expected the offline local demo profile")
    profile = DemoProfile(host_platform())
    _device(catalog_root or root, profile)
    return profile


def parse_profile(data: dict[str, Any]) -> Profile:
    required = _profile_fields(data)
    name, device, target = data["profile"], data["device_profile"], data["platform"]
    if name == "demo" or device == "demo":
        raise ReleaseError("The demo profile cannot be deployed")
    if "purpose" in data:
        if (
            data.keys() != required | {"purpose"}
            or data["offline"]
            or data["purpose"] != "qualification"
            or not isinstance(device, str)
            or device not in CANDIDATES
        ):
            raise ReleaseError("Invalid GPU qualification profile")
        candidate = qualification_profile(device)
        if name != candidate.name or target != candidate.platform:
            raise ReleaseError("Incompatible GPU qualification topology")
        return candidate
    if target not in PLATFORMS:
        raise ReleaseError("Expected Linux AMD64 or ARM64")
    if name in CPU:
        if device != "vps-cpu":
            raise ReleaseError("CPU planning requires vps-cpu")
    elif name != LEGACY.name or device != DGX or target != LEGACY.platform:
        raise ReleaseError("Unsupported installation profile, device or platform")
    gateway = data.get("gateway_port", 3080)
    console = data.get("console_port", None if name in CPU else 3090)
    ports = [gateway]
    if console is not None or name not in CPU:
        ports.append(console)
    web_console = data.get("web_console_port")
    if web_console is not None:
        ports.append(web_console)
    if any(type(port) is not int or not 1 <= port <= 65535 for port in ports):
        raise ReleaseError("Invalid published port")
    if len(set(ports)) != len(ports):
        raise ReleaseError("Published ports conflict")
    approval = data.get("weights_sha256")
    if data["offline"] and name == LEGACY.name:
        if not isinstance(approval, str) or not re.fullmatch("[0-9a-f]{64}", approval):
            raise ReleaseError("Expected an approved offline GB10 model list digest")
    elif "weights_sha256" in data:
        raise ReleaseError("Model list approval requires an offline GB10 deployment")
    vision, speech = data.get("vision_engine", "ollama"), data.get("speech", False)
    if vision not in ("ollama", "vllm") or type(speech) is not bool:
        raise ReleaseError("Invalid vision engine or speech setting")
    if (vision != "ollama" or speech) and (name != LEGACY.name or data["offline"]):
        raise ReleaseError("vLLM vision and speech require an online GB10 deployment")
    if web_console is not None and data["offline"]:
        raise ReleaseError("The web console requires an online deployment")
    return Profile(
        name,
        device,
        target,
        gateway,
        console,
        data["offline"],
        approval,
        vision,
        speech,
        web_console,
    )


def _device(root: Path, profile: Profile | DemoProfile) -> None:
    # The same flat-first precedence as the gateways. A broken override must
    # never silently fall through to the repository defaults.
    try:
        import yaml
    except ImportError:
        raise ReleaseError("Profile resolution requires PyYAML") from None
    path = root / "config/device-profiles.yaml"
    if not path.exists():
        path = root / "config/devices/profiles.yaml"
    try:
        catalog = yaml.safe_load(path.read_text(encoding="utf-8"))
        device = catalog["profiles"][profile.device]
        gpu = device["gpu"]
        arches = device["arch"]
        if not isinstance(arches, list) or profile.platform.split("/")[1] not in {
            ARCHES[a] for a in arches
        }:
            raise ReleaseError("Device architecture mismatch")
        if type(gpu["count"]) is not int:
            raise ReleaseError("Invalid device GPU count")
        if isinstance(profile, DemoProfile) or profile.cpu or profile.native:
            if (
                gpu["vendor"] != "none"
                or gpu["count"] != 0
                or gpu.get("memory_gb", 0) != 0
            ):
                raise ReleaseError("CPU plan requires a device without GPUs")
            if (
                isinstance(profile, Profile)
                and profile.cpu
                and device["serving"] != "none"
            ):
                raise ReleaseError("CPU plan cannot use a local engine")
        elif profile.qualification:
            spec = CANDIDATES[profile.device]
            mutex = device["gpu_mutex"]
            if (
                profile != qualification_profile(profile.device)
                or device["deploy_target"] != spec.location
                or gpu["vendor"] != "nvidia"
                or gpu["count"] != spec.count
                or gpu["memory_gb"] != spec.memory_gb
                or device["models"]["llm"] != spec.model
                or device["port_bind_host"] != "127.0.0.1"
                or mutex["mode"] != ("single_heavy" if spec.count == 1 else "multi_gpu")
                or (
                    spec.count > 1
                    and mutex["device_by_group"] != {"A": 0, "B": 0, "C": 0}
                )
            ):
                raise ReleaseError(
                    "GPU qualification target differs from the device catalog"
                )
        elif (
            gpu["vendor"] != "nvidia"
            or gpu["count"] != 1
            or gpu["memory_gb"] != 128
            or gpu["memory_type"] != "unified"
            or device["serving"] != "ollama"
        ):
            raise ReleaseError("Incompatible GB10 device")
    except (OSError, yaml.YAMLError, KeyError, TypeError, AttributeError) as exc:
        raise ReleaseError("Missing or malformed device catalog entry") from exc


def local_models(devices: str, registry: str, device: str) -> dict[str, str]:
    """Ollama tag and license of the device's text model, then its vision model."""
    try:
        import yaml
    except ImportError:
        raise ReleaseError("Profile resolution requires PyYAML") from None
    models = {}
    try:
        selected = yaml.safe_load(devices)["profiles"][device]["models"]
        registered = yaml.safe_load(registry)["registry"]
        for family in ("llm", "vlm"):
            entry = registered[selected[family]]
            tag = entry["ollama_tag"]
            if entry["family"] != family or not re.fullmatch(OLLAMA_TAG, tag):
                raise ReleaseError(f"Device {family} model has no usable Ollama tag")
            models[tag] = str(entry["license"])
    except (yaml.YAMLError, KeyError, TypeError) as exc:
        raise ReleaseError("Missing or malformed local model registration") from exc
    if len(models) != 2:
        raise ReleaseError("Expected separate text and vision models")
    return models


def site_models(root: Path, device: str) -> dict[str, str]:
    catalog = root / "config/device-profiles.yaml"
    if not catalog.exists():
        catalog = root / "config/devices/profiles.yaml"
    try:
        return local_models(
            catalog.read_text(encoding="utf-8"),
            (root / "config/models/registry.yaml").read_text(encoding="utf-8"),
            device,
        )
    except OSError as exc:
        raise ReleaseError("Missing model registry or device catalog") from exc


@dataclass(frozen=True)
class Plan:
    profile: Profile
    layers: list[str]
    images: dict[str, str | None]
    gpu: dict[str, int]
    model: str | None
    portable: bool = False
    vision_model: str | None = None

    def summary(self, commit: str | None) -> dict[str, Any]:
        p = self.profile
        if p.qualification:
            spec = CANDIDATES[p.device]
            return {
                "version": 1,
                "profile": p.name,
                "device_profile": p.device,
                "platform": p.platform,
                "support": p.support,
                "source_commit": commit,
                "location": spec.location,
                "services": self.images,
                "layers": self.layers,
                "ports": {},
                "access": "internal",
                "gpu_count": spec.count,
                "gpu_memory_gb": spec.memory_gb,
                "gpu_reservations": self.gpu,
                "placement": "exclusive-by-uuid",
                "engine": "ollama",
                "model_requirement": self.model,
                "required_keys": [],
                "checks": [
                    "weights",
                    "gpu-placement",
                    "parallel-streams",
                    "disconnect",
                    "restart",
                ],
            }
        return {
            "version": 1,
            "profile": p.name,
            "device_profile": p.device,
            "platform": p.platform,
            "access": "loopback",
            "offline": p.offline,
            "support": p.support,
            "source_commit": commit,
            "layers": self.layers,
            "compose_profiles": list(p.compose_profiles),
            "services": self.images,
            "ports": {
                name: f"127.0.0.1:{host}:{target}"
                for name, (host, target) in p.ports.items()
            },
            "gpu_reservations": self.gpu,
            "gpu_count": 1 if self.gpu else 0,
            "gpu_memory_gb": 128 if self.gpu else 0,
            "required_keys": [
                "POSTGRES_PASSWORD",
                "PLATFORM_ADMIN_KEY",
                "JOB_SECRET_KEYS",
                *(
                    ["CONSOLE_ORIGIN", "CONSOLE_SECRET_KEYS"]
                    if p.web_console_port
                    else []
                ),
                *(
                    [
                        "BABILUS_REMOTE_" + field
                        for field in (
                            "ID",
                            "MODEL",
                            "HOST",
                            "IP",
                            "PORT",
                            "CA_DER",
                            "TOKEN",
                        )
                    ]
                    if p.name == "cpu-remote"
                    else []
                ),
            ],
            "storage": {
                name: {
                    target: {
                        "source": "data"
                        if self.portable and source == "/opt/babilus"
                        else source,
                        "read_only": ro,
                    }
                    for target, (source, ro) in mounts.items()
                }
                for name, mounts in mounts_for(p).items()
                if name in self.images
            },
            "model_requirement": self.model
            or (
                "ci-fixture"
                if p.native
                else "authorized-cloud-provider"
                if p.name == "cpu-cloud"
                else "private-tls-provider"
            ),
            "checks": [
                *(["cached-images"] if p.offline else []),
                *(["model-checksums"] if p.offline and self.model else []),
                "schema",
                "service-health",
                "gateway-ready",
                *(["remote-tls-model"] if p.name == "cpu-remote" else []),
                *(["ollama-show", "local-inference"] if self.model else []),
                *(["vision-model"] if p.vision_engine == "vllm" else []),
            ],
        }


def resolve(root: Path, profile: Profile, pins: dict[str, str]) -> Plan:
    _device(root, profile)
    images = {
        service: pins.get(variable(role)) for role, service in profile.roles.items()
    }
    if not profile.cpu:
        images["ollama"] = declared_ollama(root)
    if profile.vision_engine == "vllm":
        images["vllm-vlm"] = declared_vllm(root)
    if profile.qualification:
        import yaml

        spec = CANDIDATES[profile.device]
        try:
            registry = yaml.safe_load(
                (root / "config/models/registry.yaml").read_text(encoding="utf-8")
            )
            entry = registry["registry"][spec.model]
            tag = entry["ollama_tag"]
            if (
                entry["family"] != "llm"
                or entry["mutex_group"] != "A"
                or tag != spec.model.replace("-", ":", 1)
            ):
                raise ReleaseError("Unexpected GPU qualification model")
        except (OSError, yaml.YAMLError, KeyError, TypeError) as exc:
            raise ReleaseError("Missing or malformed model registry") from exc
        return Plan(profile, profile.layers(), images, {"ollama": spec.count}, tag)
    portable = (root / "portable.json").exists()
    if portable and (profile.vision_engine != "ollama" or profile.speech):
        # The signed package neither lists these images nor rehearses their switch.
        raise ReleaseError("Portable sites support neither vLLM vision nor speech")
    if portable and profile.web_console_port:
        # A new release directory would not receive the console key file.
        raise ReleaseError("Portable sites do not support the web console")
    local = not profile.cpu and not profile.native
    model, vision = site_models(root, profile.device) if local else (None, None)
    return Plan(
        profile,
        profile.layers(),
        images,
        {name: 1 for name in ("ollama", "vlm-service", "vllm-vlm") if name in images}
        if local
        else {},
        model,
        portable,
        vision,
    )


def mounts_for(profile: Profile) -> dict[str, dict[str, tuple[str, bool]]]:
    if profile.offline and not profile.cpu:
        return {
            **MOUNTS,
            "ollama": {**MOUNTS["ollama"], "/models": ("../../weights/models", True)},
        }
    return MOUNTS


def _verify_mounts(
    name: str, service: dict[str, Any], root: Path | None, profile: Profile
) -> None:
    volumes = service.get("volumes", [])
    expected = mounts_for(profile).get(name, {})
    if (
        name == "gateway"
        and service.get("environment", {}).get("HOST_LOG_RELAY_DIR") == "service-logs"
    ):
        # A private site overlay can bind only this directory, never the Docker socket.
        if root is None:
            raise ReleaseError("A relay mount needs an installation root")
        directory = root / ".service-logs"
        if (
            not directory.is_dir()
            or directory.resolve() != directory
            or directory.stat().st_uid != os.getuid()
            or directory.stat().st_mode & 0o077
            or any(
                p.name != "babilus-logs.sock" or p.is_symlink() or not p.is_socket()
                for p in directory.iterdir()
            )
        ):
            raise ReleaseError("Expected a private relay socket directory")
        expected = {**expected, "/host/root/service-logs": (".service-logs", True)}
    if len(volumes) != len(expected) or {v["target"] for v in volumes} != set(expected):
        raise ReleaseError(f"Unexpected mount targets for {name}")
    for volume in volumes:
        source, read_only = expected[volume["target"]]
        actual = volume["source"]
        if source in {"postgres_data", "valkey_data", "ollama_data", "vllm_vision"}:
            valid = volume["type"] == "volume" and actual == source
        else:
            valid = volume["type"] == "bind" and not Path(actual).is_relative_to("/dev")
            if source == "/opt/babilus" and root is not None:
                valid = valid and actual == host_mount(root)
            elif source == "../../weights/models" and root is not None:
                valid = valid and Path(actual) == root.parents[1] / "weights/models"
            elif source.startswith("/"):
                valid = valid and actual == source
            elif source != "FACE_DATA_DIR" and root is not None:
                valid = valid and Path(actual) == root / source
        if not valid or volume.get("read_only", False) is not read_only:
            raise ReleaseError(f"Unexpected mount source or permissions for {name}")


def verify_topology(
    document: dict[str, Any], plan: Plan, *, root: Path | None = None
) -> None:
    services = document["services"]
    if set(services) != set(plan.images):
        raise ReleaseError("Resolved service set differs from the deployment plan")
    network = document["networks"]["internal"]
    if network.get("driver") != "bridge" or network.get("external"):
        raise ReleaseError("Expected a project-local bridge")
    for name, image in plan.images.items():
        service = services[name]
        if service.get("platform", plan.profile.platform) != plan.profile.platform:
            raise ReleaseError(f"Unexpected platform for {name}")
        if (
            not image
            or service.get("image") != image
            or not re.search("@" + DIGEST + "$", image)
        ):
            raise ReleaseError(f"Unexpected image for {name}")
        if set(service.get("networks", {})) != {"internal"} or service.get(
            "network_mode"
        ):
            raise ReleaseError(f"Unexpected network access for {name}")
        bindings = service.get("ports", [])
        ports = plan.profile.ports.get(name)
        if ports is None:
            if bindings:
                raise ReleaseError(f"Unexpected published port for {name}")
        elif (
            len(bindings) != 1
            or bindings[0].get("host_ip") != "127.0.0.1"
            or bindings[0].get("protocol") != "tcp"
            or bindings[0].get("published") != str(ports[0])
            or bindings[0].get("target") != ports[1]
        ):
            raise ReleaseError(f"Expected one loopback binding for {name}")
        if any(
            service.get(field)
            for field in (
                "devices",
                "gpus",
                "device_cgroup_rules",
                "privileged",
                "runtime",
            )
        ):
            raise ReleaseError(f"Unexpected device access for {name}")
        _verify_mounts(name, service, root, plan.profile)
        reservations = (
            service.get("deploy", {}).get("resources", {}).get("reservations", {})
        )
        expected = []
        if name in plan.gpu:
            expected.append(
                {"driver": "nvidia", "capabilities": ["gpu"], "count": plan.gpu[name]}
            )
        if reservations.get("devices", []) != expected:
            raise ReleaseError(f"Unexpected GPU reservation for {name}")
