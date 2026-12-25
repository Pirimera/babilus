# Babilus platform config

Runtime configuration for the gateway, workers, and training pipeline. All paths are relative to the config directory, resolved via `BABILUS_CONFIG_DIR` (see below).

## Existing installations

The provider and device catalogs live at `providers/registry.yaml` and `devices/profiles.yaml` in new checkouts. Keep the logical loader keys `providers.yaml` and `device-profiles.yaml`. For each catalog, Python and Rust read a site’s existing flat file first. This preserves local overrides during upgrades. If both formats are present, reconcile edits before retiring the old file. Keep the flat files for any release that must still support an older runtime on rollback.

## Three sources of truth

| Concern | Location | Answers |
|---------|----------|---------|
| **Who runs inference** | `providers/registry.yaml` | Local workers, cloud endpoints, provider capabilities and per-model tasks |
| **Which model IDs** | `models/` (merged bundle) | Registry metadata, platform task routing defaults, GPU mutex, training targets |
| **Hardware capacity** | `devices/profiles.yaml` | Architecture, GPU capacity and per-device model overrides. [Deployment profiles](../deploy/profiles/README.md) select services and ports. Compose lists here are legacy hints. |

Consumers sync tenant policy through `PUT /v1/admin/tenants/{tenant_id}/policy`. For [CPU remote](../docs/deployment/README.md#cpu-remote), the site owner registers one TLS endpoint outside the catalog. Tenant policy grants access by endpoint ID, model and task.

Effective routing at runtime: **tenant policy + device profile + platform defaults** (see `packages/babilus-runtime/src/routing_catalog.rs`).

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
│   ├── library.yaml          # Suggested local models shown in the console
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

Gateway and training load a **merged** document via `packages/babilus-shared/src/babilus_shared/models_bundle.py`:

1. If `models/routing.yaml` exists → merge all `models/*.yaml` fragments.
2. Otherwise → fall back to monolithic `models.yaml` (legacy installs only).

| Fragment | Top-level keys | Typical edits |
|----------|----------------|---------------|
| `manifest.yaml` | `version` | Release / audit only |
| `defaults.yaml` | `models` | Change platform production model picks |
| `registry.yaml` | `registry` | Add model metadata, HuggingFace IDs, Ollama names, mutex group |
| `library.yaml` | `library` | Recommended local models in the catalog. Never a routing grant |
| `routing.yaml` | `task_routing` | Platform two-slot routing (also via admin API) |
| `gpu.yaml` | `gpu_mutex_groups`, `vllm` | GPU exclusivity, vLLM boot parameters |
| `training.yaml` | `training` | LoRA / fine-tune targets and eval thresholds |

**Local model names:** no service contains a model name. The gateway reads the name in
Ollama from the registry entry and sends it with each request, so a changed entry needs
no restart. `ollama_tag` is a tag the install scripts can pull. `ollama_model` names a
model the operator created in Ollama and takes precedence. A model without either is
requested by its ID. Existing sites that use `turkish-gemma-9b-t1` on Ollama must add
`ollama_model: turkish-gemma-9b` to its entry before upgrading. The former IDs
`qwen3-vl` and `llava-next-34b` need their own entries with an `ollama_tag`.

**Admin persist:** `PUT /v1/admin/routing/catalog` writes **only** `models/routing.yaml` when the split layout is present.

**Install scripts:** `tools/models/install-model.sh` and `tools/models/install-all-models.sh` read `models/registry.yaml`.

## Live cloud model lists

The gateway reads each configured provider's model list on startup, every six
hours and through `POST /v1/admin/catalog/refresh`. PostgreSQL keeps the last
successful list. `GET /v1/admin/catalog/models` and the console mark new,
registered, used and no longer listed models. Discovery changes neither routing
nor tenant grants. A cloud route changes only as its mode below allows.
The same refresh reads the public deprecation pages of OpenAI, Anthropic and
Google, without the provider key. Allow outbound HTTPS to
`developers.openai.com`, `platform.claude.com` and `aistudio.google.com`. A page
that is unreachable or no longer has a readable table is reported in the console
and keeps the known dates. Dates of other providers are entered in the console or
through `PUT /v1/admin/cloud/retirements`. A manual date wins over the page.
Sites installed before `library.yaml` was added show no suggested local models
until the operator copies it from the release defaults.

## Change a cloud model

The console's models page and `PUT /v1/admin/cloud/routes/{route_id}` replace the
model of an existing cloud route. The provider must list the model. The gateway
sends a small synthetic request first and stores the lowest reasoning setting the
model accepts. A failed trial changes nothing. The console offers the previous
model for a return, which also passes a trial.

Each route has one mode, applied after every list refresh:

| Mode | Effect |
|------|--------|
| `notify` | Never changes the model |
| `successor` (default) | Changes to the approved successor when the current model retires |
| `newest` | Also follows newer versions of the same series, such as `claude-sonnet-4-6` to `claude-sonnet-5` |

Approve a successor per route in the console. It may belong to another series or
provider and must pass a trial. The change happens 14 days before a confirmed
retirement date, after a second trial. It also happens when the provider no longer
lists the model and rejects a request for it. A failed trial leaves the route
unchanged, appears in the console and is repeated at the next refresh. Without an
approved successor nothing changes and the console shows a warning.

Providers often publish only the earliest possible date. Such a date is shown but
never triggers a change. Enter the date manually once the provider confirms it.
The console marks dates within 90 days. Uncovered routes also appear in a banner
on every page within 30 days. There is no email notification.

Prices can differ between models. A successor at another provider sends the
route's requests to that provider, under the same tenant cloud permission. Tenants
with their own `task_overrides` keep their model until their policy is synced
again. The model table shows how many tenants use a retiring model.

`models/routing.yaml` holds these additions beside `task_routing`:

| Key | Content |
|-----|---------|
| `cloud_models` | Models registered on this site, their tasks and reasoning setting |
| `device_text_routing` | Replacement cloud slots of a device profile |
| `cloud_routes` | Mode, approved successor and previous model of each route |

Preserve this file during upgrades. Releases before schema 015 ignore the added
keys and reject routes to models missing from `providers/registry.yaml`. Return
those routes to a packaged model before a rollback.

## Local model catalog

The console's catalog page searches Hugging Face through the gateway. It shows the
entries in `models/library.yaml` and saved favorites first. The gateway compares
each file with the device memory and free disk space and separates incompatible
models. The install endpoint repeats that check and rejects anything incompatible.
The estimate is the file size plus ten percent and 1.5 GiB. One model may use 90%
of a dedicated GPU, 75% of unified memory or 60% of system memory. Downloads keep
20 GiB of disk free. `HOST_DISK_PATHS` must name a mounted path on the disk that
holds Docker volumes, because the check uses its free space.

Ollama downloads single-file GGUF models and must report the reviewed SHA-256. The
optional [vLLM server](../docs/operations/runbook.md#vllm-migration-gb10--single-gpu)
downloads complete safetensors repositories at the reviewed revision. Its estimate is
the file size plus ten percent and 8 GiB. It accepts models with a chat template and
without custom Python code. Repositories that require publisher approval need the
site's own `HF_TOKEN` on that server. Everything else is listed but cannot be
installed. The check covers size and format. It cannot tell whether the pinned engine
supports a newly released architecture. A downloaded model needs a registry entry
before routing accepts it. The ID of a vLLM model is `vllm:publisher/name`. The `cpu-remote` profile never contacts Hugging Face.

## Device profile model inherit

`devices/profiles.yaml` → `profiles.*.models` may override platform picks. Missing keys inherit from `models/defaults.yaml`:

- Explicit string → override
- `null` → no inherit for that key
- Key omitted → inherit `models.{family}.{slot}`

The Rust runtime reads model and device catalogs via [config.rs](../packages/babilus-runtime/src/config.rs).

Set active profile with `DEVICE_PROFILE` in `.env` (default: `dgx-spark-gb10`).

## Physical GPU assignments

Each local provider resolves the URL and service name from its `worker_service`.
Declare that service once under `gpu_mutex_groups` in [models/gpu.yaml](models/gpu.yaml).
Only `light` services bypass GPU admission on a GPU host.

- `single_heavy` shares device 0 across A, B and C.
- `multi_gpu` requires `gpu_mutex.device_by_group` with one zero-based physical GPU ordinal per heavy group. The supplied stack shares an Ollama instance, so all groups default to 0. After pinning workloads to separate devices, set the actual placement in [devices/profiles.yaml](devices/profiles.yaml). For example, `{A: 0, B: 1, C: 2}` allows concurrent execution on three different cards. The mapping describes placement and does not change worker affinity.
- `none` requires a CPU-only profile with zero GPUs.

Keep the gateway and consumer on the same placement, Valkey and PostgreSQL database.
Drain active work before changing the mapping. A heavy inference needs both a renewable
Valkey lease and a PostgreSQL session advisory lock on its device. Each active device
holds one pooled connection through worker response cleanup. Use direct connections
or session pooling. Transaction pooling cannot preserve session locks. Valkey key loss
alone cannot make a busy card available. If both stores lose ownership, pause dispatch
and confirm the inference backends are idle before resuming.

## Config resolution

Priority for `BABILUS_CONFIG_DIR`:

1. Explicit `override` argument (tests)
2. `BABILUS_CONFIG_DIR` environment variable
3. Look for `config/` at the caller’s anchor and its ancestors. Without an anchor, start in the working directory.
4. `/app/config` (container default)

### Loaders

The gateway, VLM and training import the [installed package](../packages/babilus-shared/). A process shares one YAML cache across its model and prompt readers.

| Module | Role |
|--------|------|
| `packages/babilus-shared/src/babilus_shared/config_loader.py` | Single YAML load + cache; `resolve_config_dir`, `load_config_yaml` |
| `packages/babilus-shared/src/babilus_shared/models_bundle.py` | Merge `models/*` or legacy monolith |
| `packages/babilus-shared/src/babilus_shared/prompt_loader.py` | Prompt YAML + locale overlay |
| `packages/babilus-runtime/src/config.rs` | `model catalog`, routing admin persist |
| `packages/babilus-runtime/src/config.rs` | `providers/registry.yaml` |
| `packages/babilus-runtime/src/config.rs` | `devices/profiles.yaml` |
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

Mount `BABILUS_CONFIG_DIR` writable for the gateway when using admin APIs:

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

- **Prompts:** Task instructions with locale overlays. Gateway adds tenant-specific merges in `packages/babilus-runtime/src/prompt_catalog.rs`; workers use `_shared/prompt_loader.py` for platform-only resolution.
- **Schemas:** JSON documents under `schemas/`. Check the Rust handlers against [OpenAPI](../contracts/openapi.yaml).

## Voices and tenants

- **`voices/default.yaml`:** Platform voice catalog. An empty `profiles: []` list is valid at bootstrap.
- **`tenants/`:** Startup YAML seeds missing PostgreSQL policies only. Existing tenants keep their current keys and permissions. Duplicate tenant IDs or bearer digests in the files skip all conflicting entries. Copy `*.yaml.example` → `*.yaml` only on hosts that need local seed data.

## Fresh install

`deploy/install/bootstrap.sh` creates `config/{tenants,prompts,schemas,voices}` under the install target. Copy repo config files or symlink the whole `config/` tree.

See also: `docs/deployment/fresh-install.md`, `docs/deployment/README.md`, `AGENTS.md`.

## Optional second local capability model

On a device already serving both registered LLMs, the operator can add this
mapping under the applicable profile in `devices/profiles.yaml`. No second model
is approved in the shipped profiles. Verify that the worker actually serves the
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
An administrator can compare the approved models on the console's [Evaluate page](../apps/console/README.md#evaluate)
without a tenant pin. `publishing.proofread` runs as `text_generate`, so add that task
to `tasks` for a model that should appear there as allowed.
To revert, remove the tenant pin while retaining a permitted default slot,
then remove the device approval when no tenant depends on it.

### The same model with thinking

Local requests run with thinking off. To compare one model with and without
thinking on the Evaluate page, approve it again under a name of its own. The
`dgx-spark-gb10` profile ships with this entry:

```yaml
capability_models:
  qwen3-30b-a3b-thinking:
    model: qwen3-30b-a3b
    thinking: true
    max_tokens: 8192
    max_seconds: 300
    structured_output: true
    tools: []
    tasks: [text_generate]
```

| Field | Meaning |
|-------|---------|
| Name | Any name that is not a registered model ID |
| `model` | Registered ID of the model. It can be the device's own model |
| `max_tokens` | 1024 to 32768 output tokens for thinking and answer together. Other targets have 1024 |
| `max_seconds` | 10 to 600 seconds for one call, including the wait for the device. Other targets have 45 |

All four settings are required. A mistake shows as `INVALID_SETTINGS` in the
preview, and the target receives nothing. Only evaluations can use the target. A
tenant pin to its name returns 503, and live requests keep thinking off.

Before the first run:

1. Deploy the gateway and `llm-service` from the same release. An older worker
   ignores the setting, so the gateway refuses its answers.
2. Check the context length of the engine. It must hold the text, the thinking and
   the answer. Otherwise Ollama can drop the start of the text without an error.
3. Open the preview on the Evaluate page and run one text before a whole
   comparison. A comparison of 52 texts makes 52 calls for each target and repeat.

`THINKING_UNAVAILABLE` means that the engine cannot think with this model or sent
no sign of it. `OUTPUT_LIMIT_REACHED` means that `max_tokens` was used up before the
answer was complete. Ollama applies the reply schema after thinking. vLLM receives no
JSON format with thinking, because without a reasoning parser it would suppress the
thinking. The gateway checks the answer in both cases.

To revert, remove the entry. A comparison in progress then ends as incomplete, and
stored reports stay readable.
