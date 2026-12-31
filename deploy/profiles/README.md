# Deployment profiles

Use the [release launcher](../../tools/release/production-stack-up.sh) to preview the service set before preparing a machine. The [device catalog](../../config/devices/profiles.yaml) describes hardware and routing capacity. A deployment profile selects services, ports and model requirements. Tenant policy and provider credentials still govern each outbound request.

## Checkout demo

[demo.json](demo.json) is reserved for the [offline walkthrough](../../examples/quickstart/README.md#çevrimdışı-demo). It selects the host Linux AMD64 or ARM64 architecture, the GPU-free `dev-local` device, loopback access and offline operation. The resolver checks the profile fields and the device catalog. Only `tools/dev/demo.py` accepts this combination. The installation schema and release launcher reject it, and device bundles omit it. Never set `DEVICE_PROFILE` or `BABILUS_DEPLOYMENT_PROFILE` to `demo` on a service.

## Support today

| Profile | Device and Linux architecture | Services and Compose layers | Supported operations |
| --- | --- | --- | --- |
| [nvidia-single](nvidia-single.json) (default) | `dgx-spark-gb10`, ARM64 | 11 services from [prod](../compose/prod.yaml), [inference](../compose/inference.yaml) and [gpu](../compose/gpu.yaml). Ollama and VLM share one GPU. | [Release procedure](../../docs/deployment/README.md), including local Qwen3 readiness checks |
| [cpu-cloud](cpu-cloud.json) | `vps-cpu`, AMD64 or ARM64 | [control](../compose/control.yaml) with optional [console](../compose/web-console.yaml). Requires an authorized cloud provider for inference. | [plan, check, up and verify-running](../../docs/deployment/README.md#cpu-cloud) |
| [cpu-remote](cpu-remote.json) | `vps-cpu`, AMD64 or ARM64 | Same four services and optional console. Requires a private model endpoint with TLS. | [plan, check, up and verify-running](../../docs/deployment/README.md#cpu-remote) |
| [Workstation](nvidia-workstation.json) and [rented GPU](nvidia-rented.json) | Linux AMD64, one dedicated NVIDIA GPU | One Ollama engine and one text worker on an internal network | [Qualification only](../../docs/deployment/gpu-qualification.md) |
| [nvidia-multi](nvidia-multi.json) | Linux AMD64, four dedicated H100s | One engine with exclusive access to all four physical devices and one text worker | [Qualification only](../../docs/deployment/gpu-qualification.md) |
| Native smoke test | `dev-local`, AMD64 or ARM64 | 12 services from prod and inference without GPU reservation | [Release](../../.github/workflows/release.yml) and Rust rehearsals |

The four CPU services are gateway, job-consumer, PostgreSQL and Valkey. Both CPU profiles support text, chat and queued `content.enrich` without a local model or GPU. For a disconnected site use the [offline portable installer](../../docs/deployment/offline.md). Other GPUs are tracked in [hardware qualification](../../docs/deployment/gpu-qualification.md). Use [base](../compose/base.yaml) for [local development](../../.agents/skills/local-dev/SKILL.md).

## Preview without Docker

A [portable installation](../../docs/deployment/portable.md) saves its profile in `deployment.json`. Use `"$SITE/current/tools/release/production-stack-up.sh" plan`. The following examples use the checkout or original installation layout.

Run from the checkout or installation root with Python 3.11 and PyYAML. The launcher prefers the installed training environment, then the tools environment, then system Python. In a clean checkout, `python3 tools/dev/sync-python.py tools` prepares the parser.

```bash
./tools/release/production-stack-up.sh plan
./tools/release/production-stack-up.sh plan --profile deploy/profiles/cpu-cloud.json
./tools/release/production-stack-up.sh plan --profile deploy/profiles/cpu-remote.json
```

The [resolver](../../tools/lib/deployment.py) reads the profile, hardware catalog and available image pins. It skips `.env`, host probes and provider calls. The JSON lists required key names, mount requirements, ports, GPU reservations and planned health checks. Without a release file, unpinned entries and the source commit are `null`. Use `--release path/to/release.env` to override the default `release.env`. A checkout without `.release-source` can preview a manifest without verifying its installed revision.

For AMD64 GPU candidates, keep `purpose` set to `qualification` and omit both port fields. Use `plan` to preview the isolated services and `check` with a matching release manifest for an offline Compose check. Only a [verified signed package](../../docs/deployment/gpu-qualification.md) offers the hardware test. The production launcher rejects startup and transitions for these profiles.

For a supported installation, copy an example and follow [schema v1](schema.json). Set all six required fields. Use `access: "loopback"` and keep `offline: false` in release profiles used from a checkout. Signed portable `install --offline` saves `offline: true` and requires local images. Offline GB10 also requires `weights_sha256` and adds the read-only [model overlay](../compose/offline-models.yaml). Optional host ports must be distinct integers from 1 through 65535. The gateway defaults to 3080. For a headless installation omit both Console ports. A legacy `console_port` selects the same personal-account Console. When both fields exist, `web_console_port` takes precedence and only one port is published. On an online GB10 checkout, `"vision_engine": "vllm"` adds the [vLLM vision server](../../docs/operations/runbook.md#vision-on-vllm-gb10) and `"speech": true` adds the CPU speech service. `"web_console_port": 3091` adds the [console with personal accounts](../../docs/operations/runbook.md#console-accounts) on CPU and GB10, including portable installations. The launcher uses the selected ports for Compose and the gateway readiness probe. Keep secrets out of the profile.

## Check a prepared bundle

```bash
./tools/release/production-stack-up.sh check
```

For a separate CPU rehearsal bundle, set `DEVICE_PROFILE=vps-cpu` in its private `.env` and run the following command.

```bash
./tools/release/production-stack-up.sh check --profile deploy/profiles/cpu-cloud.json
```

`check` requires Docker Compose, a matching `.release-source`, a pinned manifest and private settings including `POSTGRES_PASSWORD` and `PLATFORM_ADMIN_KEY`. It compares the rendered configuration in memory and stops before any pull or startup. Both application roles must resolve to the planned device. Keep the rendered Compose output private. An offline check cannot confirm physical GPU memory, installed weights, provider access or running services.

The production manifest includes all 14 image roles. Explicit CPU profiles also accept exactly `SOURCE_COMMIT` and the selected roles' `*_IMAGE` pins. The bundle installer still requires the full manifest. Both Rust images use [control.yaml](../compose/control.yaml). Keep the same profile, project name and [bundle](../releases/runtime-bundle.txt) layout through a release and its rollback.
