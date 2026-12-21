# Babilus platform config

Runtime configuration for the gateway, workers, and training pipeline. All paths are relative to the config directory, resolved via `BRAIN_CONFIG_DIR` (see below).

## Existing installations

The provider and device catalogs live at `providers/registry.yaml` and `devices/profiles.yaml` in new checkouts. Keep the logical loader keys `providers.yaml` and `device-profiles.yaml`. For each catalog, Python and Rust read a site’s existing flat file first. This preserves local overrides during upgrades. If both formats are present, reconcile edits before retiring the old file. Keep the flat files for any release that must still support an older runtime on rollback.

## Three sources of truth

| Concern | Location | Answers |
|---------|----------|---------|
| **Who runs inference** | `providers/registry.yaml` | Local workers, cloud endpoints, provider capabilities and per-model tasks |
| **Which model IDs** | `models/` (merged bundle) | Registry metadata, platform task routing defaults, GPU mutex, training targets |
| **Hardware capacity** | `devices/profiles.yaml` | Architecture, GPU capacity and per-device model overrides. [Deployment profiles](../deploy/profiles/README.md) select services and ports. Compose lists here are legacy hints. |

Consumers sync tenant policy through `PUT /v1/admin/tenants/{tenant_id}/policy`. For [CPU remote](../docs/deployment/README.md#cpu-remote), the site owner registers one TLS endpoint outside the catalog. Tenant policy grants access by endpoint ID, model and task.

Effective routing at runtime: **tenant policy + device profile + platform defaults** (see `packages/brain-runtime/src/routing_catalog.rs`).

## Directory layout

```
config/
├── README.md                 # This file
├── providers/registry.yaml            # Unified provider registry
├── devices/profiles.yaml      # Hardware / deployment profiles
├── models.yaml               # Deprecated stub — use models/ split layout
├── models/
│   ├── manifest.yaml         # Bundle version
│   ├── defaults.yaml         # models.{family}.{slot} production picks
│   ├── registry.yaml         # Per-model HuggingFace / serving metadata
│   ├── routing.yaml          # task_routing sync/async (admin-writable)
│   ├── gpu.yaml              # gpu_mutex_groups + vllm boot/steady tuning
│   └── training.yaml         # Fine-tune target definitions
├── prompts/
│   └── catalog.yaml          # Base instructions and tr/en/ar overlays
├── schemas/                  # JSON Schema v1 documents (admin export / docs)
├── voices/
│   └── default.yaml          # Platform voice catalog (may be empty at bootstrap)
└── tenants/
    └── *.yaml.example        # Optional first-run policy templates (copy to *.yaml)
```

## Models split bundle

Gateway and training load a **merged** document via `packages/brain-shared/src/brain_shared/models_bundle.py`:

1. If `models/routing.yaml` exists → merge all `models/*.yaml` fragments.
2. Otherwise → fall back to monolithic `models.yaml` (legacy installs only).

| Fragment | Top-level keys | Typical edits |
|----------|----------------|---------------|
| `manifest.yaml` | `version` | Release / audit only |
| `defaults.yaml` | `models` | Change platform production model picks |
| `registry.yaml` | `registry` | Add model metadata, HuggingFace IDs, mutex group |
| `routing.yaml` | `task_routing` | Platform two-slot routing (also via admin API) |
| `gpu.yaml` | `gpu_mutex_groups`, `vllm` | GPU exclusivity, vLLM boot parameters |
| `training.yaml` | `training` | LoRA / fine-tune targets and eval thresholds |

**Admin persist:** `PUT /v1/admin/routing/catalog` writes **only** `models/routing.yaml` when the split layout is present.

**Install scripts:** `tools/models/install-model.sh` and `tools/models/install-all-models.sh` read `models/registry.yaml`.

## Device profile model inherit

`devices/profiles.yaml` → `profiles.*.models` may override platform picks. Missing keys inherit from `models/defaults.yaml`:

- Explicit string → override
- `null` → no inherit for that key
- Key omitted → inherit `models.{family}.{slot}`

The Rust runtime reads model and device catalogs via [config.rs](../packages/brain-runtime/src/config.rs).

Set active profile with `DEVICE_PROFILE` in `.env` (default: `dgx-spark-gb10`).

## Physical GPU assignments

Each local provider resolves the URL and service name from its `worker_service`.
Declare that service once under `gpu_mutex_groups` in [models/gpu.yaml](models/gpu.yaml).
Only `light` services bypass GPU admission on a GPU host.

- `single_heavy` shares device 0 across A, B and C.
- `multi_gpu` requires `gpu_mutex.device_by_group` with one zero-based physical GPU ordinal per heavy group. The supplied stack shares an Ollama instance, so all groups default to 0. After pinning workloads to separate devices, set the actual placement in [devices/profiles.yaml](devices/profiles.yaml). For example, `{A: 0, B: 1, C: 2}` allows concurrent execution on three different cards. The mapping describes placement and does not change worker affinity.
- `none` requires a CPU-only profile with zero GPUs.

Keep the gateway and consumer on the same placement, Redis and PostgreSQL database.
Drain active work before changing the mapping. A heavy inference needs both a renewable
Redis lease and a PostgreSQL session advisory lock on its device. Each active device
holds one pooled connection through worker response cleanup. Use direct connections
or session pooling. Transaction pooling cannot preserve session locks. Redis key loss
alone cannot make a busy card available. If both stores lose ownership, pause dispatch
and confirm the inference backends are idle before resuming.

## Config resolution

Priority for `BRAIN_CONFIG_DIR`:

1. Explicit `override` argument (tests)
2. `BRAIN_CONFIG_DIR` environment variable
3. Look for `config/` at the caller’s anchor and its ancestors. Without an anchor, start in the working directory.
4. `/app/config` (container default)

### Loaders

The gateway, VLM and training import the [installed package](../packages/brain-shared/). A process shares one YAML cache across its model and prompt readers.

| Module | Role |
|--------|------|
| `packages/brain-shared/src/brain_shared/config_loader.py` | Single YAML load + cache; `resolve_config_dir`, `load_config_yaml` |
| `packages/brain-shared/src/brain_shared/models_bundle.py` | Merge `models/*` or legacy monolith |
| `packages/brain-shared/src/brain_shared/prompt_loader.py` | Prompt YAML + locale overlay |
| `packages/brain-runtime/src/config.rs` | `model catalog`, routing admin persist |
| `packages/brain-runtime/src/config.rs` | `providers/registry.yaml` |
| `packages/brain-runtime/src/config.rs` | `devices/profiles.yaml` |
| `apps/training/config.py` | Training targets from merged models bundle |

Call `clear_config_yaml_cache()` (or gateway `clear_config_cache()`) after writes in tests.

## Validation

Cross-reference checks (registry model IDs, provider IDs, routing slots, device profile picks):

```bash
./tools/ci/validate-config.sh
```

Gateway startup runs the same checks via `validate_config_at_startup()` — warnings by default; set `REQUIRE_SECURE_CONFIG=true` to fail fast.

Legacy artifact guard (removed files must not reappear):

```bash
./tools/ci/check-config-legacy.sh
```

Both run in CI (`.github/workflows/ci.yml`).

## Writable paths in production

Mount `BRAIN_CONFIG_DIR` writable for the gateway when using admin APIs:

| Path | Written by |
|------|------------|
| `models/routing.yaml` | `PUT /v1/admin/routing/catalog` |
| `prompts/catalog.yaml` | `PUT /v1/admin/prompts/catalog` |
| `voices/default.yaml` | `PUT /v1/admin/voice/catalog` |

The three catalog APIs return a `revision` derived from the exact file bytes.
A PUT must carry the revision loaded with the draft. A missing revision returns
422. A stale draft returns 409 with `CONFIG_REVISION_CONFLICT`. Reload the
current document and reconcile edits before saving again. On Linux, all writers
must share the directory lock and atomic rename semantics of the mounted volume.
Edit companion files only during a coordinated deployment.

Routing PUTs patch named tasks. Omitting `fallback` preserves the current value.
Sending `fallback: null` removes the platform fallback. A tenant override with
this value also stops inheritance from the device and platform. Vision models
come from `vision_analyze.pipeline`. Its optional cloud fallback applies only to
labels and moderation. The local speech engine is fixed by the provider.

For earlier installations, see [upgrade instructions](../docs/deployment/README.md#upgrade-an-existing-prompt-catalog).

Other fragments are normally edited in git and deployed with the release.

## Removed / do not restore

| Artifact | Replacement |
|----------|-------------|
| `cloud-providers.yaml` | `providers/registry.yaml` |
| `providers/registry.yaml` → `task_cloud_routing` | `models/routing.yaml` → `task_routing.sync.*.fallback` |
| `schemas/feed_classify.v1.json`, `feed_enrich.v1.json` | `content_classify.v1.json`, `content_enrich.v1.json` |

## Prompts and schemas

- **Prompts:** Task instructions with locale overlays. Gateway adds tenant-specific merges in `packages/brain-runtime/src/prompt_catalog.rs`; workers use `_shared/prompt_loader.py` for platform-only resolution.
- **Schemas:** JSON documents under `schemas/`. Check the Rust handlers against [OpenAPI](../contracts/openapi.yaml).

## Voices and tenants

- **`voices/default.yaml`:** Platform voice catalog. An empty `profiles: []` list is valid at bootstrap.
- **`tenants/`:** Startup YAML seeds missing PostgreSQL policies only. Existing tenants keep their current keys and permissions. Duplicate tenant IDs or bearer digests in the files skip all conflicting entries. Copy `*.yaml.example` → `*.yaml` only on hosts that need local seed data.

## Fresh install

`deploy/install/bootstrap.sh` creates `config/{tenants,prompts,schemas,voices}` under the install target. Copy repo config files or symlink the whole `config/` tree.

See also: `docs/deployment/fresh-install.md`, `docs/deployment/README.md`, `AGENTS.md`.

## Optional second local capability model

On a device already serving both registered LLMs, the operator can add this
mapping under the applicable profile in `devices/profiles.yaml`. No alternative
is enabled in the shipped profiles. Verify that the worker actually serves the
requested model and that environment overrides do not force a different model.

```yaml
capability_models:
  qwen3-32b:
    structured_output: true
    tools: []
    tasks: [text_summarize]
```

Include the model in a local slot for the underlying task and set the tenant's
`models["capability.text.summarize@1.0.0"]` to `qwen3-32b` through policy sync.
The exact grant is still required. A pin selects only that target. An absent
approval, incompatible task, missing schema support or requested tool causes
503. Tool-requiring packs remain ineligible. CPU profiles remain excluded.
To revert, remove the tenant pin while retaining a permitted default slot,
then remove the device approval when no tenant depends on it.
