# Babilus tools

Start from the repository root. Choose [development](dev/), [CI](ci/), [release](release/), [diagnostics](diagnostics/) or [model management](models/). Host setup lives in [deploy/install](../deploy/install/) and [deploy/networking](../deploy/networking/).

Shared helpers live in [`lib/`](lib/) — prefer these over copy-paste inline Python or `ROOT=` resolution.

Image builds, image tests and scanning live in [`ci/`](ci/). They run from a checkout and stay outside the [device bundle](../deploy/releases/runtime-bundle.txt).

## Offline demo

Run `tools/.venv/bin/python -I tools/dev/demo.py` from a prepared checkout. The [walkthrough](../examples/quickstart/README.md#çevrimdışı-demo) covers prerequisites, simulated model replies and expected results. The [demo test](../tests/e2e/check_demo.py) runs under `bash tests/verify.sh` with disposable stores. Neither the launcher nor its profile ships in device bundles.

## Offline capability catalog

The [offline Hub](../docs/capabilities/HUB.md) checks a contribution's license and package files. Use `tools/.venv/bin/python -I tools/dev/pack_hub.py catalog` to review available versions. For an external contribution, use `submit`, record both decisions with `review`, then run `verify`, `install` and `verify --installed`. Keep the receiving team's `--review-dir` separate from incoming files. All commands work without a gateway.

From the repository root, run `tools/.venv/bin/python -I tools/lib/capability_packs.py` with the locked tools development environment. To inspect a subset or an external copy, pass one or more pack directories containing `capability.yaml`. The [reader](lib/capability_packs.py) validates the entire selection before printing a JSON index. See the [quickstart](../examples/quickstart/README.md) for examples and the [format guide](../docs/capabilities/PACK.md) for limits. This command never activates packages.

Run `tools/.venv/bin/python -m tools.lib.runtime_packs` to compare the bundled registry with the pinned source and OpenAPI. Use `--write` after reviewing a new revision. The [editor workflow](../docs/development/capability-api.md#editör-değerlendirmesi) uses `python -m tools.diagnostics.score_brief` to score a separate review of a synthetic case.

## Local MCP sessions

The [stdio adapter](../docs/development/mcp.md) uses separate permissions for incoming Hub metadata requests and outgoing tool discovery. Both are disabled by default and require explicit workspace and application grants plus operator approval. Run `tools/.venv/bin/python -m unittest tools.ci.test_mcp_stdio -v` after preparing the locked development environment.

## Public release review

Run `tools/.venv/bin/python -I tools/release/public_inventory.py --check` on a committed tree. Use `--details` for dependency versions and hashes of the reviewed examples. Follow the [publication checklist](../docs/development/public-release.md) before distributing source or images.

## Device release

Use the independently provisioned [babilusctl.py](../deploy/install/babilusctl.py) for [signed portable installation, staging and recovery](../docs/deployment/portable.md). [build_bundle.py](release/build_bundle.py) assembles the installer from committed files and the matching image manifest. The commands below describe the checkout workflow.

Run `./tools/release/production-stack-up.sh plan` to preview the default GB10 service set without Docker. Use `--profile deploy/profiles/cpu-cloud.json` for a CPU preview. Keep the same file for `check`, `up` and `verify-running`. See [deployment profiles](../deploy/profiles/README.md) for supported operations and prerequisites.

Run `./deploy/install/bootstrap.sh /path/to/release.env` from the checkout matching the successful CI release. In the device installation directory, `./tools/release/production-stack-up.sh check` validates the full profile without starting services. See the [deployment guide](../docs/deployment/README.md) for startup and role rollback. The [Rust rehearsal](../docs/deployment/README.md#rust-control-plane) provides two candidate manifests and separate commands for staging under maintenance and verifying readiness afterwards.

## Upgrading from the scripts directory

Use the new paths in a source checkout. The installed Linux bundle also exposes the previous `scripts/<command>` paths for its runtime entry points so existing timers and operator commands continue to work. A checkout uses `deploy/install/bootstrap.sh` for initial setup, `tools/dev/sync-python.py` for Python environments and `tools/ci/validate-config.sh` for configuration checks.

## Python project names

The installer accepts `tools` for checkout utilities and `training` for `apps/training`. Use the project path for a worker. Each project owns its virtual environment. Recreate it after changing directories.

## Job keys

Use [GPU qualification](../docs/deployment/gpu-qualification.md) for the dedicated AMD64 test matrix. The [host checks](lib/gpu_qualification.py) validate hardware placement. The [worker probe](diagnostics/gpu_probe.py) runs only inside the test container during a signed rehearsal.

The optional [NVIDIA sampler](diagnostics/sample-gpu.py) writes a single public utilization and memory sample. Follow the [mount and permissions guide](../docs/operations/gpu-telemetry.md) before enabling it.

Run `python3 deploy/install/init-job-keys.py` for a fresh development database. It creates `.job-keys.env` in the installation root with mode `0600` and preserves an existing file. Pass the deployment directory as the only argument to initialize a device before its first upgrade to version 008. Restore the original keys when restoring a database. Follow the [upgrade and rotation procedure](../docs/operations/runbook.md#job-keys-and-version-008).

## Locked Python environments

Run [sync-python.py](dev/sync-python.py) from the repository root with Python 3.11 or newer. The [root manifest](../pyproject.toml) pins uv. The installer reuses that version or installs it temporarily using pip. It selects a 3.11 interpreter for each service. The [lockfile](../uv.lock) contains the resolved versions and hashes for eight workers, training and check tools. The installer stops if a manifest no longer matches the lock.

Until Pillow 13.1.0 ships, the lock pins the [upstream ImageMath fix](https://github.com/python-pillow/Pillow/pull/10641) by commit and SHA-256. Linux image workers and the Linux integration tests build Pillow from source. On Ubuntu 24.04, install these packages before syncing those environments or the development tools.

```bash
sudo apt-get update
sudo apt-get install --no-install-recommends build-essential pkg-config libjpeg-dev zlib1g-dev \
  libwebp-dev libtiff-dev libavif-dev libfreetype-dev liblcms2-dev
```

When fixed wheels are available, update the Pillow minimums, remove the source override and its inventory allowlist, regenerate the lock and retire the temporary build dependencies. Keep the codec checks and run the audits without exemptions.

Each service owns a dedicated `.venv`. Sync can replace the interpreter and remove undeclared packages in that directory. Use `--environment /path/to/dedicated/venv` to target a separate deployment directory. Worker modules currently share the top-level name `src`. Run them from their own directories. The installer uses `--no-install-project` for the selected service. It installs [babilus-shared](../packages/babilus-shared/) as a wheel with `--no-editable`. After changing shared code, sync each affected environment again and restart the service. Omit `--dev` for a runtime-only environment.

```bash
python3 tools/dev/sync-python.py tools --dev
tools/.venv/bin/ruff check tools/ci tools/database workers apps/training packages/babilus-shared
tools/.venv/bin/mypy --strict packages/babilus-shared/src
bash tests/verify.sh

python3 tools/dev/sync-python.py workers/llm --dev
python3 tools/dev/sync-python.py workers/llm --check-wheel
# Each worker includes ../tests/test_contract.py in its pytest testpaths.
(cd workers/llm && .venv/bin/python -m pytest -q)

python3 tools/dev/sync-python.py training --dev
python3 tools/dev/sync-python.py training --check-wheel
apps/training/.venv/bin/python -m pytest -q apps/training/tests
```

Run `--check-wheel` separately to build and install a service and its runtime dependencies in a disposable environment. It verifies the shared wheel against the source, then imports the service entry point in isolated Python mode with the checkout’s config directory. It leaves the local `.venv` intact.

For dependency changes edit the owning manifest, run `uv lock --python 3.11` with the pinned resolver, then review the lock diff. Use `--upgrade-package NAME` for a deliberate version refresh. Verify with `uv lock --check` and rerun the affected checks. CI and Docker consume the lock in read-only mode. Build each Python image from the repository root, for example `docker build -f workers/Dockerfile --build-arg WORKER=llm .`.

## Clean Python image tests

From the repository root, use an environment with PyYAML and a Docker daemon with Buildx. The training environment has the required Python dependency.

```bash
python3 tools/dev/sync-python.py training
apps/training/.venv/bin/python tools/ci/python_images.py
# To repeat only selected services
apps/training/.venv/bin/python tools/ci/python_images.py vlm face training
```

The [catalog](../workers/worker-images.yaml) supplies the build arguments for local tests and CI. The [matrix checks](ci/test_python_images.py) compare the worker list and arguments with the project manifests and Compose. Update the catalog and Compose together when adding a worker.

Each build uses `--no-cache --target test --output=type=cacheonly` on the builder’s native architecture. Package downloads may reuse the uv download cache. The build creates new runtime environments, leaves no tagged image and publishes nothing. Network access is needed for the base image and dependency downloads. Both the runtime checks and pytest run with networking disabled.

The [runtime check](ci/check_image_runtime.py) imports the shipped service before adding development tools. The [test runner](ci/run_image_tests.py) uses the code in `/app` with tests mounted read-only. A skipped test or module fails the build. The final stage in the [worker](../workers/Dockerfile) and [training](../apps/training/Dockerfile) Dockerfiles inherits only the runtime layers.

## Image security checks

The [runtime installer](lib/python-runtime.sh) sets up the same CPython patch release and non-root accounts in the worker and training images. When changing uv, update the root pin, the shared package build backend and both Dockerfile image digests together. Keep the interpreter pin explicit and retest compiled dependencies on both architectures.

CI uses [native Buildx groups](ci/native_images.py) on separate Linux AMD64 and
ARM64 runners. Both Rust targets share one Bake invocation per platform. Each
fresh builder resolves pinned Rust base images. Other runtime builds refresh
OS packages with the build cache disabled. The test jobs cache Cargo registry
downloads and uv data separately from images and installed environments.

[OCI assembly](ci/image_index.py) joins the two native layouts, checking blob
hashes, platform metadata and provenance references. The scan command accepts
`batch DIRECTORY` for multiple `ROLE/layout` directories. It downloads one
Trivy database per batch and checks any existing `ROLE/index.sha256` before
accepting the results. See [release reuse](../docs/deployment/README.md#release-reuse).

To reproduce the release gate, use a Linux builder with AMD64 and ARM64 support, Docker Buildx, Skopeo and jq. From the repository root, run

```bash
layout=$(mktemp -d)
docker buildx build --no-cache --platform linux/amd64,linux/arm64 \
  --output "type=oci,tar=false,dest=$layout" --target gateway -f apps/gateway/Dockerfile .
bash tools/ci/scan-images.sh oci "$layout"
```

The scan downloads the Trivy database first. Each actual scan runs offline with read-only access to saved images. Either platform failing, an unexpected platform, a missing image or a scanner error blocks publication. The local layout is disposable. To recheck a published index use `bash tools/ci/scan-images.sh release IMAGE@sha256:DIGEST`. The [gate tests](ci/test_scan_images.py) use jq and simulate registry and scanner results without pulling images.

Development, [disposable CI stores](ci/stores/compose.yml) and release builds share the [PostgreSQL](../deploy/images/postgres/Dockerfile) and [Valkey](../deploy/images/valkey/Dockerfile) recipes. Review the upstream digests there. The AMD64 integration job runs `bash tools/ci/scan-images.sh stores` on the test tags. Production uses separate OCI indexes scanned on both architectures. To check a store with the command above, replace `--target gateway -f apps/gateway/Dockerfile .` with `deploy/images/postgres` or `deploy/images/valkey` and use a fresh layout for each.

## Shared library (`tools/lib/`)

| Module | Role |
|--------|------|
| [`common.sh`](lib/common.sh) | `babilus_repo_root`, `babilus_env_file`, `babilus_load_env_file` |
| [`load_registry.py`](lib/load_registry.py) | Read `config/models/registry.yaml` (split or legacy monolith) |
| [`model_install_plan.py`](lib/model_install_plan.py) | Registry-driven install plans + executor for `install-model.sh` |
| [`babilus_cli.py`](lib/babilus_cli.py) | Dev/smoke helpers: `load_repo_env`, `hash_key`, `request_json` |
| [`install-runtime-bundle.sh`](lib/install-runtime-bundle.sh) | Copy device runtime paths from [`runtime-bundle.txt`](../deploy/releases/runtime-bundle.txt) |

[`bootstrap.sh`](../deploy/install/bootstrap.sh) copies the checkout bundle to `BABILUS_ROOT` (default `/opt/babilus`), including `tools/`, `apps/training/` and Compose files. Set `BABILUS_INSTALL_TRAINING=true` for a new [training environment](../docs/deployment/README.md#upgrade-the-weekly-dataset-environment). Existing environments are refreshed automatically.

**Shell usage:**

```bash
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"
ROOT="$(babilus_repo_root "${BASH_SOURCE[0]}")"
babilus_load_env_file "$ROOT"   # optional
```

**Registry CLI:**

```bash
python3 tools/lib/load_registry.py list
python3 tools/lib/load_registry.py field qwen3-30b-a3b huggingface
```

## Environment variables

| Variable | Used by | Default |
|----------|---------|---------|
| `BABILUS_ROOT` | bootstrap, setup-cloudflared | `/opt/babilus` |
| `BABILUS_DATA` | install-model | `/opt/babilus/data/models` or repo `data/models` |
| `COMPOSE_PROJECT` | docker compose wrappers | `deploy` |
| `GATEWAY_URL` | smoke | `http://127.0.0.1:3080` |
| `PLATFORM_ADMIN_KEY` | admin smoke, seed | from `.env` |
| `TENANT_API_KEY` / `TENANT_API_KEY_HASH` | smoke tests | from `.env` |
| `HF_TOKEN` | install-model | from `.env` |
| `OLLAMA_CONTAINER` | install-model | `deploy-ollama-1` |
| `IMAGE_TAG` | redeploy-inference-ui | `local` |

Repo `.env` is loaded by Python smoke scripts via `babilus_cli.load_repo_env()` and by bash via `babilus_load_env_file`.

## Script catalog

### CI / guard (run in GitHub Actions)

| Script | Purpose |
|--------|---------|
| [`check-config-legacy.sh`](ci/check-config-legacy.sh) | Block removed config artifacts; require split models layout |
| [`check-images.sh`](ci/check-images.sh) | Start the native Rust services with [disposable catalogs and schema](ci/stage-image-fixtures.sh) and check health and maintenance mode |
| [`prepush.py`](ci/prepush.py) | Scan outgoing commits for secrets, then run the [fast checks](ci/fast_checks.py). Runs [before each push](../CONTRIBUTING.md#before-every-push) or by hand |
| [`python_images.py`](ci/python_images.py) | Build the clean image tests and emit the CI matrices |
| [`scan-images.sh`](ci/scan-images.sh) | Check runtime images and locked Rust dependencies with Trivy |
| [`test_install.py`](../packages/babilus-shared/tests/test_install.py) | Check installed files and package location in each service environment |
| [`validate-config.sh`](ci/validate-config.sh) | Cross-reference `config/models/*` ↔ `providers/registry.yaml` |

### Device setup & security

| Script | Purpose | Docs |
|--------|---------|------|
| [`install-base-system.sh`](../deploy/install/install-base-system.sh) | Docker, NVIDIA toolkit, base packages | [FRESH-INSTALL](../docs/deployment/fresh-install.md) |
| [`bootstrap.sh`](../deploy/install/bootstrap.sh) | Create `/opt/babilus` layout + copy config/compose | [FRESH-INSTALL](../docs/deployment/fresh-install.md) |
| [`setup-tailscale.sh`](../deploy/networking/setup-tailscale.sh) | Admin ZTNA SSH | [deploy/networking/tailscale](../deploy/networking/tailscale/README.md) |
| [`setup-cloudflared.sh`](../deploy/networking/setup-cloudflared.sh) | Public API tunnel (device path only) | [deploy/networking/cloudflared](../deploy/networking/cloudflared/README.md) |
| [`harden-host.sh`](../deploy/install/harden-host.sh) | UFW + SSH hardening | [DEVICE-SECURITY](../docs/operations/device-security.md) |
| [`audit-device-security.sh`](diagnostics/audit-device-security.sh) | Post-setup security audit | [DEVICE-SECURITY](../docs/operations/device-security.md) |
| [`release_inventory.py`](diagnostics/release_inventory.py) | Compare role and image plans with optional read-only local observations | [Release matrix](../docs/deployment/release-matrix.md) |

### Inference & models

| Script | Purpose |
|--------|---------|
| [`install-model.sh`](models/install-model.sh) | Install one registry model (plan from `config/models/registry.yaml`) |
| [`install-all-models.sh`](models/install-all-models.sh) | Install all models in registry order |
| [`install-vision-model.sh`](models/install-vision-model.sh) | Download the pinned vision model for `vllm-vlm` and verify it |
| [`production-stack-up.sh`](release/production-stack-up.sh) | [Verified GB10 release](../docs/deployment/README.md#production-release) with Ollama and independent gateway and consumer images |
| [`build-tr-face-index.py`](models/build-tr-face-index.py) | Build TR celebrity FAISS index |

### Training & maintenance

| Script | Purpose |
|--------|---------|
| [`migrate-prompt-catalog.py`](dev/migrate-prompt-catalog.py) | Merge staged prompt files into a single catalog before [upgrading](../docs/deployment/README.md#upgrade-an-existing-prompt-catalog) |
| [`run-training-pipeline.py`](models/run-training-pipeline.py) | Export task feedback, prepare a dataset and report historical metrics |
| [`weekly-train.sh`](models/weekly-train.sh) | Prepare a dataset with heavy-mode thresholds. No maintenance or promotion. |

Systemd unit: [`deploy/systemd/babilus-weekly-train.service`](../deploy/systemd/babilus-weekly-train.service) runs `/opt/babilus/tools/models/weekly-train.sh` — installed by [`bootstrap.sh`](../deploy/install/bootstrap.sh) via [`runtime-bundle.txt`](../deploy/releases/runtime-bundle.txt).

### Development & smoke tests

| Script | Purpose |
|--------|---------|
| [`dgx.py`](dev/dgx.py) | [Try a working tree on a DGX](../docs/development/dgx.md) without a release. [`dgx_remote.py`](dev/dgx_remote.py) is its device side |
| [`seed-dev-tenant.py`](dev/seed-dev-tenant.py) | Register a dev tenant via admin API |
| [`sync-publikit.py`](dev/sync-publikit.py) | Update or verify the [Publikit copy](../packages/publikit/README.md) |
| [`sync-smoke-tenant.py`](dev/sync-smoke-tenant.py) | Re-sync consumer tenant policy to local Valkey |
| [`smoke-test-stack.py`](diagnostics/smoke-test-stack.py) | Platform smoke (health, text, jobs, F2 admin checks) |
| [`smoke-editor-babilus.py`](diagnostics/smoke-editor-babilus.py) | Editor/proxy payload smoke (proofread, SEO, vision) |
| [`scaffold-worker.sh`](dev/scaffold-worker.sh) | Scaffold a new inference worker |

### Manual / local only (not in CI)

| Script | Purpose | Notes |
|--------|---------|-------|
| [`f2-closure-check.sh`](diagnostics/f2-closure-check.sh) | Rebuild gateway + extended smoke + training dry-run | F2 milestone checklist; run manually before release |
| [`redeploy-inference-ui.sh`](release/redeploy-inference-ui.sh) | Rebuild gateway, consumer, VLM and Console in a development checkout | Overlaps with `production-stack-up.sh` / compose |

## Conventions

1. **Repo root resolution** — use `tools/lib/common.sh` or `babilus_cli.repo_root_for_script`, not hardcoded paths.
2. **Secrets** — never commit `.env`, tunnel credentials, or model weights. Cloudflare config lives under `BABILUS_ROOT/cloudflared/`, not repo-root `cloudflared/` (see [deploy/networking/cloudflared/README.md](../deploy/networking/cloudflared/README.md)).
3. **Config reads** — use `load_registry.py` / `model_install_plan.py`; add `ollama_tag`, `huggingface`, `base`, `embedder` to registry — not hardcoded model IDs in install scripts.
4. **Python smoke tools** — stdlib + `tools/lib/babilus_cli.py` only; no gateway package install required.
5. **New scripts** — add a row to this README and wire CI if the script is a guard.

## Quick commands

```bash
# Local dev tenant
python tools/dev/seed-dev-tenant.py --tenant-id demo

# Stack smoke (after docker compose up)
python tools/diagnostics/smoke-test-stack.py

# Config guards (same as CI)
./tools/ci/check-config-legacy.sh
./tools/ci/validate-config.sh

# Device audit
./tools/diagnostics/audit-device-security.sh --save
```

## Related docs

- [config/README.md](../config/README.md) — platform YAML layout
- [docs/deployment/fresh-install.md](../docs/deployment/fresh-install.md) — on-prem device setup
- [docs/operations/runbook.md](../docs/operations/runbook.md) — vLLM isolated boot/stop
- [AGENTS.md](../AGENTS.md) — agent entry point

## Blind evidence review

Run `python -m tools.diagnostics.blind_review legal.clauses` or replace
the task with `publishing.brief` in the tools environment. Both are labeled
simulations. The legal candidate deliberately omits an exception.
A rollback recommendation changes no routes.

For a private review, call `replay(name, case_id, models, run, simulation=False)`
with two distinct versioned model labels and an approved local adapter.
The adapter receives model, task and a fresh copy of the pinned request.
Return output, attempts and optionally latency_ms and total_tokens. Verify the
actual model in the adapter. Keep the second return value private. Give the
first to a reviewer who fills in claims, status_correct and missing_correct
using the [editor rubric](../docs/development/capability-api.md).
Call `report(packet, private)` to reveal the mapping after review. Missing
measurements remain null. A single case cannot authorize promotion.
