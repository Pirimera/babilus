# Babilus

[babilus.ai](https://babilus.ai) · [babilus.dev](https://babilus.dev)

Babilus is a multi-tenant AI gateway for teams that want to compare models on their own tasks, enforce tenant policies and switch providers without changing client applications. Run the same software on a CPU host with a remote provider or on a supported NVIDIA system.

[English quickstart](examples/quickstart/README.en.md) · [Türkçe](README.tr.md) · [API contract](contracts/openapi.yaml) · [Apache-2.0](LICENSE)

**Status** · The [Rust gateway and consumer](apps/gateway/README.md) are the control plane for new releases. Workers and training use Python. [CI](.github/workflows/ci.yml) exercises Rust on fresh and upgraded databases. Relevant pull requests also run [native image checks](.github/workflows/rust-images.yml) on AMD64 and ARM64. [Release and deployment](docs/deployment/README.md#deploy-flow) run separately from normal pushes. Check the [installed manifest](docs/deployment/release-matrix.md) before planning a site upgrade.

Training currently prepares datasets. Model promotion, image generation and voice cloning are disabled.

[Documentation](docs/README.md) · [Architectural decisions](docs/decisions/README.md) · [Roadmap](docs/roadmap/README.md)

## Try a capability example offline

**Run the [offline demo](examples/quickstart/README.md#çevrimdışı-demo)** on Linux AMD64 or ARM64 as a non-root user. Install Rust 1.100.1, PostgreSQL server tools and Valkey, then prepare the Python 3.11 environment once with `python3 tools/dev/sync-python.py tools --dev`.

```bash
cargo build --locked --workspace --release
tools/.venv/bin/python -I tools/dev/demo.py
```

Watch a policy denial, remove a source from a quote check and verify a signed job result. The Rust gateway and consumer use disposable PostgreSQL and Valkey instances. Model replies are labeled simulations. Add `--json` for a machine-readable report. The demo needs no Docker, GPU or provider credentials.

Inspect [a source-based brief or a clause extraction](examples/quickstart/README.md) without a GPU or API key. These [experimental packs](capabilities/README.md) contain synthetic inputs and expected outputs. The gateway supports [source-cited editorial drafts](docs/development/capability-api.md#kaynaklı-editoryal-özet) with the pinned `publishing.brief` 0.1.0 pack, an explicit tenant grant and a local model. Each citation must match a supplied source version. An editor checks the claims. The same path supports [legal.clauses 0.1.0](docs/capabilities/legal.md) for review by a lawyer. [`publishing.proofread` 0.1.0](docs/development/capability-api.md#metin-içi-tutarlılık-denetimi) marks contradictions inside one document by position and never rewrites it. Four packs remain offline.

For a working API example, [check a quote against supplied sources](docs/development/capability-api.md). The gateway supports `evidence.quote` when an administrator enables that version for your tenant. It runs locally without a model. A separate grant enables [single-source drafts](docs/development/capability-api.md#tek-kaynaktan-yerel-özet) through `text.summarize` 1.0.0. This capability requires the configured local LLM and always returns a result for review.

## Quick start (local dev)

```bash
# New disposable checkout only. Preserve existing configuration and keys.
cp -n .env.example .env
# Set DEVICE_PROFILE=dev-local and unique admin and database secrets in .env.
python3 deploy/install/init-job-keys.py
docker compose --env-file .env -f deploy/compose/base.yaml up -d --build valkey postgres gateway job-consumer

# Health check
curl http://127.0.0.1:3080/health
```

For an existing database, follow the [job protocol and receiver upgrade procedure](docs/operations/runbook.md#job-protocol-versions-009-and-010) before starting the new release. Restore the original `.job-keys.env` alongside backups from version 008 onward.

Install with Python 3.11+ and pip or the resolver pinned in [pyproject.toml](pyproject.toml). See [locked environments](tools/README.md#locked-python-environments) for the per-service test commands and the lock update procedure. Run the [clean image tests](tools/README.md#clean-python-image-tests) to check system packages and runtime imports across all eight workers and training.

## Architecture

```
Client → TLS proxy → Rust gateway :3080
                                      ├─ sync → LLM / VLM / TTS
                                      └─ async → PostgreSQL + Valkey → job consumer → workers
```

See [docs/architecture/overview.md](docs/architecture/overview.md) for full design.

## Repo structure

```
babilus/
├── apps/
│   ├── gateway/              # Rust gateway binary, health probe and shared image build
│   ├── job-consumer/         # Rust queue consumer binary
│   ├── ops-console/          # Private administration UI
│   ├── console/              # Its React successor with personal accounts
│   └── training/             # Feedback and dataset pipeline
├── packages/                 # Rust core, jobs, shared runtime, Python utilities and Publikit
├── workers/                  # Independently packaged inference services
├── capabilities/             # Data-only experimental task packages
├── examples/                 # Offline Python and TypeScript examples
├── contracts/                # OpenAPI, schemas and protocol vectors
├── config/                   # Providers, devices and model catalogs
├── database/                 # PostgreSQL schema and ordered migrations
├── deploy/                   # Installation, Compose and networking
├── tests/                    # Cross-service checks and comparisons
├── tools/                    # Development, validation, release and diagnostic commands
└── docs/                     # Guides, decisions and roadmap
```

## API

- Base path: `/v1`
- Auth: `Authorization: Bearer <tenant_api_key>`
- Spec: [contracts/openapi.yaml](contracts/openapi.yaml)

## Deploy targets

The [portable installer](docs/deployment/portable.md) prepares a Linux CPU or DGX Spark site without Git or a training environment. It saves the [deployment profile](deploy/profiles/README.md) for service selection and sets `DEVICE_PROFILE` for routing and capacity. The checkout launcher defaults to the 12-service DGX Spark stack. See [CPU cloud](docs/deployment/README.md#cpu-cloud) or [CPU remote](docs/deployment/README.md#cpu-remote) for provider setup and [hardware qualification](docs/deployment/gpu-qualification.md) for hardware acceptance.

| Profile | Use case |
|---------|----------|
| `dgx-spark-gb10` | On-prem DGX Spark (default) |
| `h100-80gb` / `h100-80gb-x4` | Datacenter H100 targets. Validate GPU placement separately. |
| `a100-80gb` / `rtx-4090-24gb` | NVIDIA targets pending deployment validation |
| `cloud-gpu-l40s-48gb` / `cloud-gpu-a10-24gb` | Cloud GPU targets pending deployment validation |
| `vps-cpu` | On Linux AMD64 or ARM64 use `cpu-cloud` for cloud providers or `cpu-remote` for one private TLS model. Both support authorized text, chat and queued enrichment. |
| `dev-local` | Local dev, mock workers |

The [AMD64 GPU qualification procedure](docs/deployment/gpu-qualification.md) exercises an isolated text engine and worker on dedicated hardware. These six AMD64 NVIDIA candidates still need hardware acceptance.

For an existing NVIDIA installation with a matching release bundle, follow the [production release procedure](docs/deployment/README.md#production-release). Keep the original Compose project and volume names. The GPU reservation file requires the inference service definitions.

## Installation and development

Start with the [installation guide](docs/deployment/fresh-install.md). Operators install a signed release and keep site configuration outside Git. A release does not start a deployment.

See the [contribution guide](CONTRIBUTING.md), [security reporting policy](SECURITY.md), [agent instructions](AGENTS.md) and [source and release checklist](docs/development/public-release.md).

## Compatibility

This source tree uses the Babilus namespace throughout. The change affects
configuration, executable names, callback headers, metrics, storage defaults and
release verification. **Existing installations require a coordinated migration.**
Read the [transition checklist](docs/deployment/namespace.md) before upgrading.
New images use `ghcr.io/pirimera/babilus-*`.

## License

Babilus is distributed under the [Apache License 2.0](LICENSE). See [NOTICE](NOTICE), the [Cargo dependency inventory](DEPENDENCIES.md) and [third-party notices](packages/babilus-runtime/THIRD_PARTY.md). Third-party software, model weights and external services have their own terms. No model weights are included in this source tree.
