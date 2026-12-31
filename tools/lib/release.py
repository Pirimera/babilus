"""Build and verify the image manifest used by CI, first install and device upgrades."""

import argparse
import base64
import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

sys.path.insert(
    0, str(Path(__file__).resolve().parents[2] / "packages/babilus-shared/src")
)
from babilus_shared.remote import KEYS, Remote, remote_target

from tools.lib import deployment

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = "ghcr.io/pirimera/babilus"
ReleaseError = deployment.ReleaseError
variable = deployment.variable
DIGEST = deployment.DIGEST
RUST = deployment.RUST
SERVICES = deployment.SERVICES
STORES = deployment.STORES
REQUIRED = deployment.LEGACY.required
ROLES = (*SERVICES, "training", "image-gen", "tts", "console")
TEXT_ENGINES = ("LOCAL_TEXT_TRANSPORT", "LLM_ENGINE", "OLLAMA_URL", "VLLM_SERVER_URL")


def repository(role: str) -> str:
    return f"{REGISTRY}-rust-{role}" if role in RUST else f"{REGISTRY}-{role}"


def manifest(commit: str, digests: Path) -> str:
    lines = [f"SOURCE_COMMIT={commit}"]
    for role in ROLES:
        digest = (digests / f"{role}.digest").read_text().strip()
        lines.append(f"{variable(role)}={repository(role)}@{digest}")
    content = "\n".join(lines) + "\n"
    parse_manifest(content)
    return content


def rust_roles(pins: dict[str, str]) -> list[str]:
    roles = [
        role
        for role in RUST
        if pins[variable(role)].startswith(f"{REGISTRY}-rust-{role}@")
    ]
    if roles == ["gateway"]:
        raise ReleaseError("Rust gateway requires the Rust job consumer")
    return roles


def parse_manifest(
    content: str, *, previous: bool = False, preview: deployment.Profile | None = None
) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in content.splitlines():
        key, _, value = line.partition("=")
        if key in values:
            raise ReleaseError("Duplicate release field")
        values[key] = value
    # An older installation pinned both stores in Compose. Only read its
    # application identities for upgrade checks and single-role rollback.
    roles = ROLES
    # Explicit CPU profiles may omit unselected roles. The generic release and
    # rollback readers still require the complete manifest (or the archived format).
    if preview and preview.cpu and len(values) == len(preview.roles) + 1:
        roles = tuple(preview.roles)
    if previous and all(variable(role) not in values for role in STORES):
        roles = tuple(role for role in ROLES if role not in STORES)
    # The retired admin proxy is valid only as evidence of an older install.
    if previous and "OPS_CONSOLE_IMAGE" in values:
        roles = (*roles, "ops-console")
    # Releases before the new console have no image for it.
    if previous and variable("console") not in values:
        roles = tuple(role for role in roles if role != "console")
    # Releases before the rename published the same store as "redis".
    if previous and "REDIS_IMAGE" in values:
        roles = tuple("redis" if role == "valkey" else role for role in roles)
    if set(values) != {"SOURCE_COMMIT", *(variable(role) for role in roles)}:
        raise ReleaseError("Unexpected or missing release fields")
    if not re.fullmatch("[0-9a-f]{40}", values["SOURCE_COMMIT"]):
        raise ReleaseError("Expected a full source commit")
    rust = rust_roles(values)
    if not previous and rust != list(RUST):
        raise ReleaseError("Both Rust control-plane images are required")
    for role in roles:
        repository = f"rust-{role}" if role in rust else role
        prefix = re.escape(f"{REGISTRY}-{repository}@")
        if not re.fullmatch(prefix + DIGEST, values[variable(role)]):
            raise ReleaseError(f"Invalid immutable image reference for {role}")
    return values


def release(
    root: Path,
    file: Path,
    rollback: tuple[str, Path] | None = None,
    *,
    preview: deployment.Profile | None = None,
) -> dict[str, str]:
    pins = parse_manifest(file.read_text(), preview=preview)
    if (root / ".release-source").read_text().strip() != pins["SOURCE_COMMIT"]:
        raise ReleaseError("Release artifact and installed source commit differ")
    if rollback:
        role, previous = rollback
        if role not in ("gateway", "job-consumer"):
            raise ReleaseError("Invalid rollback role")
        field = variable(role)
        pins[field] = parse_manifest(previous.read_text(), previous=True)[field]
        if rust_roles(pins) != list(RUST):
            raise ReleaseError("Use a complete archived bundle for a legacy rollback")
    return pins


def verify_release(commit: str, file: Path, installed: Path | None = None) -> None:
    pins = parse_manifest(file.read_text())
    if pins["SOURCE_COMMIT"] != commit:
        raise ReleaseError("Release artifact and checkout differ")
    if installed is not None and installed.exists():
        active = parse_manifest(installed.read_text(), previous=True)
        if rust_roles(active) != rust_roles(pins):
            raise ReleaseError(
                "Runtime change requires a separately approved offline migration"
            )


def transition(previous: dict[str, str], target: dict[str, str]) -> str:
    """One control-plane replacement, in either direction, on one release."""
    changed = set(previous.items()) - set(target.items())
    if len(changed) == 1 and rust_roles(previous) == rust_roles(target) == list(RUST):
        for role in RUST:
            if changed == {(variable(role), previous[variable(role)])}:
                return role
    raise ReleaseError(
        "Expected one Rust role update on the same source and worker images"
    )


def validate_keyring(pairs: list[tuple[str, object]]) -> dict[str, str]:
    """Check the same version names and encoded key sizes as the job runtime."""
    keys: dict[str, str] = {}
    for version, encoded in pairs:
        if (
            version in keys
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", version)
            or not isinstance(encoded, str)
            or len(base64.b64decode(encoded, validate=True)) != 32
        ):
            raise ReleaseError("Invalid job key. Restore the original site keyring")
        keys[version] = encoded
    return keys


def registration(path: Path | None) -> str:
    if (
        not path
        or path.is_symlink()
        or not path.is_file()
        or path.stat().st_mode & 0o077
    ):
        raise ReleaseError("cpu-remote needs a private --remote-env file")
    settings = {}
    for line in path.read_text().splitlines():
        key, separator, value = line.partition("=")
        if not separator or key not in KEYS or key in settings:
            raise ReleaseError("Expected one assignment per remote setting")
        settings[key] = value
    remote_target({**settings, "BABILUS_DEPLOYMENT_PROFILE": "cpu-remote"}, cpu=True)
    return "".join(f"{key}={value}\n" for key, value in settings.items())


def verify_remote(target: Remote) -> None:
    try:
        target.probe()
    except (OSError, ValueError, http.client.HTTPException, RecursionError):
        raise ReleaseError("Remote TLS or model verification failed") from None


def verify_text_engines(services: dict[str, Any], *, offline: bool = False) -> None:
    """Both control-plane roles and the worker must reach the same text engines."""
    gateway = services["gateway"]["environment"]
    consumer = services["job-consumer"]["environment"]
    for key in TEXT_ENGINES:
        if not gateway.get(key) or gateway[key] != consumer.get(key):
            raise ReleaseError(f"{key} must match on the gateway and job consumer")
    transport = gateway["LOCAL_TEXT_TRANSPORT"]
    if transport not in ("worker", "direct"):
        raise ReleaseError("LOCAL_TEXT_TRANSPORT must be worker or direct")
    if transport == "direct":
        if gateway["LLM_ENGINE"].lower() not in ("ollama", "vllm", "auto"):
            raise ReleaseError("LLM_ENGINE must be ollama, vllm or auto")
        if offline and gateway["OLLAMA_URL"] != "http://ollama:11434":
            raise ReleaseError("Offline text requires the verified Ollama service")
    if "llm-service" in services:
        expected = gateway["VLLM_SERVER_URL"].rstrip("/") + "/v1"
        for role in ("gateway", "job-consumer", "llm-service"):
            former = services[role]["environment"].get("VLLM_LLM_URL")
            if former and former.rstrip("/") != expected:
                raise ReleaseError(
                    "VLLM_LLM_URL differs from VLLM_SERVER_URL. Set only VLLM_SERVER_URL"
                )


def verify_config(
    content: str,
    pins: dict[str, str],
    *,
    native: bool,
    plan: deployment.Plan | None = None,
    root: Path | None = None,
) -> Remote | None:
    if plan is None:
        plan = deployment.resolve(
            ROOT, deployment.read_profile(None, native=native), pins
        )
    document = json.loads(content)
    deployment.verify_topology(document, plan, root=root)
    services = document["services"]
    if rust_roles(pins) != list(RUST):
        raise ReleaseError("Both Rust control-plane images are required")
    for role, binary in RUST.items():
        service = services[role]
        entrypoint = service.get("entrypoint")
        command = service.get("command")
        probe = service["healthcheck"]["test"]
        if (
            service["environment"].get("BABILUS_RUNTIME") != "service"
            or entrypoint != [f"/usr/local/bin/babilus-{binary}"]
            or command
            or probe != ["CMD", "/usr/local/bin/babilus-health", binary]
            or not service.get("read_only")
            or "ALL" not in service.get("cap_drop", [])
            or "no-new-privileges:true" not in service.get("security_opt", [])
        ):
            raise ReleaseError(f"Invalid Rust startup for {role}")
    profiles = {
        services[role]["environment"].get("DEVICE_PROFILE", "dgx-spark-gb10")
        for role in ("gateway", "job-consumer")
    }
    if profiles != {plan.profile.device}:
        raise ReleaseError("Device profiles differ from the deployment plan")
    verify_text_engines(services, offline=plan.profile.offline)
    if any(
        "CONSOLE_SECRET_KEYS" in spec.get("environment", {})
        for role, spec in services.items()
        if role != "gateway"
    ):
        raise ReleaseError("Console keys exposed to another service")
    if plan.profile.console_port and not all(
        services["gateway"]["environment"].get(key)
        for key in ("CONSOLE_ORIGIN", "CONSOLE_SECRET_KEYS")
    ):
        raise ReleaseError(
            "The web console requires CONSOLE_ORIGIN and .console-keys.env"
        )
    target = None
    for role in ("gateway", "job-consumer"):
        env = services[role]["environment"]
        if str(env.get("BABILUS_DEPLOYMENT_PROFILE", "")).strip().lower() == "demo":
            raise ReleaseError("The demo profile cannot be deployed")
        if plan.profile.name == "cpu-remote":
            if env.get("BABILUS_DEPLOYMENT_PROFILE") != "cpu-remote" or any(
                env.get(key) != services["gateway"]["environment"].get(key)
                for key in KEYS
            ):
                raise ReleaseError("Remote model bindings differ from the plan")
            try:
                target = remote_target(env, cpu=True)
            except ValueError:
                raise ReleaseError("Invalid private model registration") from None
        elif env.get("BABILUS_DEPLOYMENT_PROFILE") == "cpu-remote" or KEYS.intersection(
            env
        ):
            raise ReleaseError("Remote credentials require the cpu-remote profile")
    if any(
        KEYS.intersection(spec.get("environment", {}))
        for role, spec in services.items()
        if role not in ("gateway", "job-consumer")
    ):
        raise ReleaseError("Remote credentials exposed to another service")
    if plan.portable:
        for role in ("gateway", "job-consumer"):
            environment = services[role]["environment"]
            keys = json.loads(
                environment.get("JOB_SECRET_KEYS", "{}"),
                object_pairs_hook=validate_keyring,
            )
            if not isinstance(keys, dict) or not keys.get(
                environment.get("JOB_SECRET_ACTIVE_VERSION", "v1")
            ):
                raise ReleaseError(
                    "Missing active job key. Restore the original site keyring"
                )
    if plan.profile.cpu:
        if services["gateway"]["environment"].get("HOST_GPU_METRICS") != "false":
            raise ReleaseError("CPU gateways must disable host GPU metrics")
        for role in ("gateway", "job-consumer"):
            env = services[role]["environment"]
            if any(
                env.get(flag, "false").lower() != "false"
                for flag in ("LLM_MOCK", "VLM_MOCK", "EMBED_MOCK")
            ):
                raise ReleaseError("CPU profiles require real external routing")
    if plan.model:
        llm = services["llm-service"]["environment"]
        vlm = services["vlm-service"]["environment"]
        if plan.profile.offline:
            engine = services["ollama"]["environment"]
            if (
                vlm.get("OLLAMA_VLM_MODEL") != plan.vision_model
                or engine.get("OLLAMA_MODELS") != "/models"
                or engine.get("OLLAMA_NOPRUNE") != "true"
                or engine.get("OLLAMA_NO_CLOUD") != "true"
            ):
                raise ReleaseError("Expected the verified offline Ollama models")
        if (
            llm["LLM_ENGINE"] != "ollama"
            or llm["OLLAMA_MODEL"] != plan.model
            or llm["LLM_MOCK"].lower() != "false"
            or vlm["VLM_ENGINE"] != plan.profile.vision_engine
            or vlm["VLM_MOCK"].lower() != "false"
            or any(
                services[role]["environment"]["LLM_ENGINE"] != "ollama"
                for role in ("gateway", "job-consumer")
            )
            or any(
                services[role]["environment"].get(flag, "true").lower() != "false"
                for role in ("gateway", "job-consumer")
                for flag in ("LLM_MOCK", "VLM_MOCK")
            )
        ):
            raise ReleaseError(
                "GB10 requires real engines. OLLAMA_MODEL and VLM_ENGINE must match the deployment profile"
            )
        if plan.profile.vision_engine == "vllm" and (
            vlm.get("VLLM_VLM_URL") != "http://vllm-vlm:8001/v1"
            or f"--served-model-name={vlm.get('VLLM_VLM_MODEL')}"
            not in services["vllm-vlm"]["command"]
            or len(
                {
                    services[role]["environment"].get("VISION_CONCURRENCY")
                    for role in ("gateway", "job-consumer")
                }
            )
            != 1
        ):
            raise ReleaseError("Vision settings differ from the vLLM server")
    return target


def check_running(output: str, required: set[str] = REQUIRED) -> None:
    running = set(output.splitlines())
    if "ops-console" in running:
        raise ReleaseError(
            "Retire the old ops-console service before activating this release"
        )
    absent = sorted(required - running)
    if absent:
        raise ReleaseError("Required services missing: " + ", ".join(absent))


def check_instances(
    base: list[str],
    root: Path,
    env: dict[str, str],
    pins: dict[str, str],
    *,
    cpu_services: set[str] | None = None,
) -> None:
    """Check role images during transitions and the whole CPU stack after startup."""

    def read(*args: str) -> list[str]:
        return subprocess.run(
            args,
            check=True,
            cwd=root,
            env=env,
            text=True,
            capture_output=True,
        ).stdout.splitlines()

    roles = tuple(sorted(cpu_services)) if cpu_services else (*RUST, *STORES)
    identifiers = read(*base, "ps", "--all", "--quiet", *roles)
    if len(identifiers) != len(roles) or not all(
        re.fullmatch("[a-f0-9]{12,64}", value) for value in identifiers
    ):
        raise ReleaseError("Expected one instance of each selected role")
    # Never capture the container environment, which contains service credentials.
    template = '{{index .Config.Labels "com.docker.compose.service"}} {{.Config.Image}}'
    if cpu_services:
        template += ' {{with (index .State "Health")}}{{.Status}}{{else}}none{{end}}'
    identities = read(
        "docker",
        "inspect",
        "--type",
        "container",
        "--format",
        template,
        *identifiers,
    )
    expected = {f"{name} {pins[variable(name)]}" for name in roles}
    if cpu_services:
        healthy = []
        for line in identities:
            identity, _, health = line.rpartition(" ")
            if health != "healthy":
                raise ReleaseError("CPU service health check failed")
            healthy.append(identity)
        identities = healthy
    if set(identities) != expected:
        raise ReleaseError("Container images differ from the selected release")


def wait_ready(port: int = 3080, *, cpu: bool = False) -> None:
    for _ in range(60):
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/ready", timeout=3
            ) as response:
                report = json.load(response)
                if isinstance(report, dict) and report.get("ready") is True:
                    if cpu and (
                        report.get("device_profile") != "vps-cpu"
                        or report.get("gpu")
                        != {"available": False, "count": 0, "mock": False}
                        or report.get("maintenance_mode") is not False
                        or report.get("dependencies")
                        != {"redis": "ok", "postgres": "ok"}
                    ):
                        raise ReleaseError(
                            "Readiness does not match the CPU deployment"
                        )
                    return
        except (OSError, ValueError):
            pass
        time.sleep(2)
    raise ReleaseError("Gateway did not report ready=true")


def compose_context(
    root: Path, pins: dict[str, str], plan: deployment.Plan
) -> tuple[list[str], dict[str, str]]:
    profile = plan.profile
    project = deployment.project_name(root)
    env = {**os.environ, **pins, "COMPOSE_PROFILES": "", "COMPOSE_REMOVE_ORPHANS": "0"}
    if env.get("BABILUS_DEPLOYMENT_PROFILE", "").strip().lower() == "demo":
        raise ReleaseError("The demo profile cannot be deployed")
    env["GATEWAY_PORT"] = str(profile.gateway_port)
    env["BABILUS_DEPLOYMENT_PROFILE"] = profile.name
    # Use the planned topology even when a required container is missing.
    env["BABILUS_HEALTH_WORKERS"] = (
        ",".join(sorted(name for name in profile.required if name.endswith("-service")))
        or "none"
    )
    env["BABILUS_HOST_MOUNT"] = deployment.host_mount(root)
    if profile.offline:
        if not plan.portable:
            raise ReleaseError(
                "Offline deployment requires a signed portable installation"
            )
        env["BABILUS_OFFLINE_MODELS"] = str(root.parents[1] / "weights/models")
    if plan.portable:
        # Use the same local daemon for inspection, cutover and readiness.
        host = env.setdefault("DOCKER_HOST", "unix:///var/run/docker.sock")
        if not host.startswith("unix:///") or env.get("DOCKER_CONTEXT"):
            raise ReleaseError("Portable releases require a local Docker socket")
        # Compose normally gives the invoking shell priority over the site file.
        for variable_name in (
            "POSTGRES_PASSWORD",
            "PLATFORM_ADMIN_KEY",
            "FACE_DATA_DIR",
            "VLLM_LLM_URL",
            *TEXT_ENGINES,
        ):
            env.pop(variable_name, None)
    if profile.cpu:
        env["HOST_GPU_METRICS"] = "false"
    if profile.console_port:
        env["WEB_CONSOLE_PORT"] = str(profile.console_port)
    base = [
        "docker",
        "compose",
        "--project-name",
        project,
        "--env-file",
        str(root / ".env"),
    ]
    for name in plan.layers:
        base += ["-f", str(root / "deploy/compose" / f"{name}.yaml")]
    for group in profile.compose_profiles:
        base += ["--profile", group]
    return base, env


def deploy(
    root: Path,
    pins: dict[str, str],
    *,
    mode: str,
    role: str | None = None,
    command: list[str] | None = None,
    previous: dict[str, str] | None = None,
    profile: deployment.Profile | None = None,
) -> None:
    native = mode == "native-smoke"
    if previous is not None:
        role = transition(previous, pins)
    elif mode == "stage":
        raise ReleaseError("Missing previous release")
    if native and os.environ.get("GITHUB_ACTIONS") != "true":
        raise ReleaseError("Native startup validation is reserved for CI")
    profile = profile or deployment.read_profile(None, native=native)
    if not profile.permits(mode):
        raise ReleaseError("Unsupported operation for this deployment profile")
    if mode != "check" and deployment.host_platform() != profile.platform:
        raise ReleaseError("Host platform differs from the deployment plan")
    if rust_roles(pins) != list(RUST):
        raise ReleaseError("Both Rust control-plane images are required")
    plan = deployment.resolve(root, profile, pins)
    if profile.qualification:
        from tools.lib.gpu_qualification import check

        check(plan)
        print("Validated isolated GPU qualification layout (Compose only)")
        return
    required = set(plan.images)
    if plan.portable and mode in ("up", "compose", "stage", "rollback"):
        if mode in ("stage", "rollback"):
            raise ReleaseError("Use babilusctl.py for portable release transitions")
        if (root.parents[1] / "current").resolve(strict=True) != root:
            raise ReleaseError("Only the selected release may start services")
        journal = root.parents[1] / ".rollout.json"
        if journal.exists() and json.loads(journal.read_bytes())["phase"] != "accepted":
            raise ReleaseError(
                "Finish or roll back the pending rollout before starting the stack"
            )
    base, env = compose_context(root, pins, plan)

    def compose(*args: str, capture: bool = False) -> str:
        return (
            subprocess.run(
                [*base, *args],
                check=True,
                cwd=root,
                env=env,
                text=True,
                capture_output=capture,
            ).stdout
            or ""
        )

    resolved = compose("config", "--format", "json", capture=True)
    remote = verify_config(resolved, pins, native=native, plan=plan, root=root)
    if profile.offline and mode != "check":
        from tools.lib import offline

        offline.preflight(root, plan)
    if remote and mode in ("up", "verify-running"):
        verify_remote(remote)
    if mode == "check":
        print(
            f"Validated {len(required)} services for {pins['SOURCE_COMMIT']} ({profile.name}, Compose only)"
        )
        return
    if mode == "compose":
        if not command or "--remove-orphans" in command:
            raise ReleaseError("Expected a Compose command without orphan removal")
        compose(*command)
        return

    def require_maintenance() -> None:
        enabled = compose(
            "exec",
            "-T",
            "valkey",
            "valkey-cli",
            "--raw",
            "GET",
            "platform:maintenance_mode",
            capture=True,
        )
        if enabled.strip() != "true":
            raise ReleaseError("Staging requires active maintenance")

    if mode == "stage":
        require_maintenance()
    if previous is not None:
        check_instances(base, root, env, previous)
    existing = compose("ps", "--all", "--services", capture=True)
    if "ops-console" in existing.splitlines():
        raise ReleaseError(
            "Remove the retired ops-console container using the previous bundle"
        )
    # Compose may emit a bare newline when the project has no containers.
    if profile.cpu and any(
        name and name not in required for name in existing.splitlines()
    ):
        raise ReleaseError(
            "Unexpected services in CPU project. Check the project and profile"
        )
    targets = [role] if role else sorted(required)
    if mode != "verify-running":
        local = ["--pull", "never"] if profile.offline else []
        if not profile.offline:
            compose("pull", *targets)
        if not role:
            stores = list(STORES)
            compose(
                "up", "-d", "--no-build", "--wait", "--no-recreate", *local, *stores
            )
        # Each Rust process checks its own keys, catalog, schema, Valkey and bindings.
        # A Compose run passes arguments to the binary entrypoint.
        for service in [role] if role else ["gateway", "job-consumer"]:
            compose("run", "--rm", "--no-deps", *local, service, "--check")
        up = ["up", "-d", "--no-build", *local, "--wait", "--wait-timeout"]
        # vLLM loads its weights before it reports healthy.
        up.append("900" if profile.vision_engine == "vllm" else "180")
        if role:
            up.append("--no-deps")
        if mode == "stage":
            require_maintenance()
        compose(*up, *targets)
    check_running(
        compose("ps", "--status", "running", "--services", capture=True), required
    )
    if mode != "rollback":
        check_instances(
            base, root, env, pins, cpu_services=required if profile.cpu else None
        )
    if mode == "stage":
        print(
            f"Staged {role} under maintenance. Verify readiness after maintenance ends."
        )
        return
    wait_ready(profile.gateway_port, cpu=profile.cpu)
    for service in RUST:
        compose(
            "exec",
            "-T",
            service,
            "/usr/local/bin/babilus-health",
            RUST[service],
            "--ready",
        )
    if plan.model:
        compose("exec", "-T", "ollama", "ollama", "show", plan.model, capture=True)
        compose("exec", "-T", "gateway", "/usr/local/bin/babilus-gateway", "--probe")
    print(f"Verified {len(required)} running services and gateway readiness")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    verify = sub.add_parser("verify")
    verify.add_argument("commit")
    verify.add_argument("file", type=Path)
    verify.add_argument("--installed", type=Path)
    builder = sub.add_parser("manifest")
    builder.add_argument("commit")
    builder.add_argument("digests", type=Path)
    preview = sub.add_parser(
        "plan", help="Show a safe deployment plan without Docker or .env"
    )
    preview.add_argument("--profile", type=Path)
    preview.add_argument("--release", type=Path)
    for name in (
        "up",
        "check",
        "native-smoke",
        "rollback",
        "compose",
        "stage",
        "verify-running",
    ):
        cmd = sub.add_parser(name)
        cmd.add_argument("--release", type=Path, default=ROOT / "release.env")
        cmd.add_argument(
            "--profile", type=Path, help="Deployment profile JSON (default: legacy DGX)"
        )
        if name in ("stage", "native-smoke"):
            cmd.add_argument("--previous", type=Path, required=name == "stage")
        if name == "rollback":
            cmd.add_argument("role", choices=["gateway", "job-consumer"])
            cmd.add_argument("previous", type=Path)
        if name == "compose":
            cmd.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    lock = None
    try:
        if args.mode in ("up", "compose") and (ROOT / "portable.json").exists():
            import fcntl

            lock = os.open(ROOT.parents[1], os.O_RDONLY | os.O_DIRECTORY)
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.mode == "verify":
            verify_release(args.commit, args.file, args.installed)
        elif args.mode == "manifest":
            print(manifest(args.commit, args.digests), end="")
        elif args.mode == "plan":
            profile = deployment.read_profile(
                deployment.profile_file(ROOT, args.profile)
            )
            file = args.release or ROOT / "release.env"
            pins = {}
            if args.release or file.exists():
                if (ROOT / ".release-source").exists():
                    pins = release(ROOT, file, preview=profile)
                else:
                    pins = parse_manifest(file.read_text(), preview=profile)
            plan = deployment.resolve(ROOT, profile, pins)
            print(json.dumps(plan.summary(pins.get("SOURCE_COMMIT")), indent=2))
        else:
            profile = deployment.read_profile(
                deployment.profile_file(ROOT, args.profile),
                native=args.mode == "native-smoke",
            )
            rollback = (args.role, args.previous) if args.mode == "rollback" else None
            pins = release(
                ROOT,
                args.release,
                rollback,
                preview=profile if profile.cpu else None,
            )
            previous = None
            if args.mode in ("stage", "native-smoke") and args.previous is not None:
                previous = release(ROOT, args.previous)
            deploy(
                ROOT,
                pins,
                mode=args.mode,
                profile=profile,
                role=getattr(args, "role", None),
                previous=previous,
                command=getattr(args, "command", None),
            )
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        subprocess.CalledProcessError,
        ReleaseError,
    ) as exc:
        message = str(exc) if isinstance(exc, ReleaseError) else type(exc).__name__
        print(f"Release failed ({message})", file=sys.stderr)
        return 1
    finally:
        if lock is not None:
            os.close(lock)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
