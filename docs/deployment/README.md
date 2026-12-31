# Deploy Guide

**Existing sites** — Complete the [namespace transition](namespace.md) before you install a newer release on a site from v0.1.0 or earlier.

For a new CPU or GB10 site, see the [signed portable installer](portable.md), [offline archives and mirrors](offline.md) and [maintenance procedure](portable.md#maintenance-window). It saves the site's profile, creates a private project and keeps site data outside versioned releases. The checkout, bootstrap and manual deployment instructions below apply to the existing layout.

## Repository layout compatibility

Use the [profile table](../../deploy/profiles/README.md) for layer selection. In a checkout use `deploy/compose/base.yaml` for development. Installed Linux bundles retain the previous `scripts/` entry points and `deploy/docker-compose*.yml` files for older automation. The installer rebases relative paths for that layout. Keep every layer in a command from the same layout. Edit the sources in `deploy/compose/` and keep the existing project name, volume names and environment files.

Run `python3 -I tools/diagnostics/release_inventory.py --table` for an offline view of the selected roles. The [release matrix](release-matrix.md) explains how to distinguish the release plan from observed containers and schema history.

Before upgrading, read the [catalog precedence rules](../../config/README.md#existing-installations). The installer preserves existing flat catalogs. Do not delete those files while an older runtime can still be restored.

> **Sıfırdan kurulum (DGX Spark örneği):** `docs/deployment/fresh-install.md`
> **Cihaz bağımsızlığı:** `config/devices/profiles.yaml` + `DEVICE_PROFILE` env

The default release targets a single Linux DGX Spark with Ollama. The CPU cloud and remote profiles start the control plane on Linux AMD64 or ARM64. The default installation path is `/opt/babilus/`. See [technology decisions](../decisions/technology-stack.md) and [hardware qualification](../deployment/gpu-qualification.md) for hardware acceptance criteria.

The [Rust service images](../../apps/gateway/README.md) provide both roles. See the [upgrade procedure](#rust-control-plane) before replacing an older installation.

## Device profiles

The [deployment profile](../../deploy/profiles/README.md) selects services. The [device catalog](../../config/devices/profiles.yaml) describes hardware and routing capacity. The launcher checks both control-plane roles against the planned device. Without `--profile`, it selects the existing ARM64 DGX Spark GB10 installation. Set `DEVICE_PROFILE=dgx-spark-gb10` in that installation's private `.env`.

Preview a target from a checkout with Python 3.11 and PyYAML. No Docker daemon or provider credentials are needed.

```bash
./tools/release/production-stack-up.sh plan
./tools/release/production-stack-up.sh plan --profile deploy/profiles/cpu-cloud.json
./tools/release/production-stack-up.sh plan --profile deploy/profiles/cpu-remote.json
```

Keep the same profile file for every step of an installed release.

## CPU cloud

The [portable installer](portable.md) handles steps 1 and 2 and saves the profile as `deployment.json`. Configure the provider and policy in step 3, then use the portable launch commands. For a checkout-based Linux bundle, use the full manifest and matching `.release-source`. Follow all four steps below. The manual deployment workflow and unprofiled checkout launcher still target DGX. Use a dedicated CPU project and separate volumes. Preserve existing job keys and take a backup before upgrading.

1. Copy [cpu-cloud.json](../../deploy/profiles/cpu-cloud.json) to a site-owned file such as `cpu.json` in the installation root. Set `platform` to `linux/amd64` or `linux/arm64` to match the host. Omit both Console port fields for the four-service stack. Add `"web_console_port": 3091` for a private Console and configure [Console accounts](../operations/runbook.md#console-accounts).
2. Set `DEVICE_PROFILE=vps-cpu` in the private `.env` and keep `LLM_MOCK`, `VLM_MOCK` and `EMBED_MOCK` false. Provide the database password, admin key and matching `.job-keys.env` as for the default release. Leave both bind addresses at `127.0.0.1`.
3. Configure a key for an approved provider. The [default device](../../config/devices/profiles.yaml) uses `ANTHROPIC_API_KEY` first and `OPENAI_API_KEY` as fallback. Keep keys out of the profile and manifest. Sync each tenant's complete policy through `PUT /v1/admin/tenants/{tenant_id}/policy`. Both `cloud_fallback.enabled` and `cloud_fallback.allow_text` must be true, and the task must be allowed.
4. Run the commands below from the prepared installation. Review the plan and validate the bindings before starting. The launcher pulls only selected roles and checks the schema before recreating applications.

```bash
export COMPOSE_PROJECT=babilus-cpu
./tools/release/production-stack-up.sh plan --profile cpu.json
./tools/release/production-stack-up.sh check --profile cpu.json
./tools/release/production-stack-up.sh up --profile cpu.json
./tools/release/production-stack-up.sh verify-running --profile cpu.json
```

Readiness checks the selected device, zero GPUs, PostgreSQL, Valkey and maintenance state. It makes no billable provider call. The private health report skips absent workers. For end-to-end acceptance, use an authorized tenant, synthetic text and a controlled callback receiver. Check for a cloud response, one completed `content.enrich` job, usage accounting and a verified callback. Repeat with cloud permission revoked and confirm that no provider request or new job appears.

Eligible tasks are text rewrite, summary, generation, translation, chat and queued `content.enrich`. Local slots and missing provider keys are skipped. With no permitted target, the gateway returns `503 TASK_UNAVAILABLE` before checking a cached result or writing a job. Embeddings, speech and media processing require local services. Existing feature denials and specific disabled-job errors take precedence. See the [HTTP contract](../../contracts/openapi.yaml).

CPU cloud supports the four commands above. Staged replacement and single-role rollback remain limited to the DGX procedure. For CPU recovery, stop new submissions and drain the queue, then restore the previously verified compatible bundle, manifest, profile and settings together. Reuse the original project and keyring. Run `check`, `up` and `verify-running` with that profile. If the schema is incompatible, follow the [restore procedure](../operations/runbook.md) before restarting. Never remove volumes to switch profiles.

## CPU remote

Use [cpu-remote.json](../../deploy/profiles/cpu-remote.json) for a single operator-managed text model on a private network. It uses the same CPU services, device, ports and four launcher commands as [CPU cloud](#cpu-cloud). The sample enables Console. Configure [Console accounts](../operations/runbook.md#console-accounts) or omit `web_console_port` for a headless installation. For a checkout, use steps 1, 2 and 4 above with the remote profile and add the registration below to the site's protected `.env`. For a [portable installation](portable.md#prepare-a-fresh-site) provide these seven settings in a separate file with mode `0600`, one unquoted assignment per line. The launcher sets `BABILUS_DEPLOYMENT_PROFILE` for both application roles.

```dotenv
BABILUS_REMOTE_ID=lab
BABILUS_REMOTE_MODEL=org/text-v1
BABILUS_REMOTE_HOST=model.lab.example
BABILUS_REMOTE_IP=10.20.30.40
BABILUS_REMOTE_PORT=8443
BABILUS_REMOTE_CA_DER=<base64-encoded-DER-certificate>
BABILUS_REMOTE_TOKEN=<dedicated-bearer-token>
```

- Replace the sample values. Use a stable lowercase endpoint ID and a versioned model ID. Assign a new ID when changing the trust boundary. Keep credentials out of the catalog, profile, logs and tenant policies. Give the token access only to model listing and the approved text model.
- Use an RFC 1918 IPv4 address reachable from the launcher and both containers. Restrict outbound network access to the designated address and port. Loopback above port 1023 is available for isolated tests. Container loopback refers to the container itself.
- Use a lowercase DNS hostname covered by a certificate DNS SAN. TLS uses that name and the supplied CA. The client connects directly to the fixed IP, bypassing DNS lookup, proxies and redirects. Obtain the CA through a trusted channel. To encode a PEM certificate, run `openssl x509 -in model-ca.pem -outform DER | openssl base64 -A`. Never supply the CA private key.
- `check` validates the local settings without a connection. Before startup and when verifying a release, the launcher sends an authenticated `GET /v1/models` with a five-second socket timeout. Require a JSON `data` array with the exact model `id`, within 1 MiB. A TLS, authorization or model mismatch stops this step. The gateway's `/ready` remains independent of the provider.

Merge this example into the complete tenant policy and sync through `PUT /v1/admin/tenants/{tenant_id}/policy`. Preserve existing authentication, quotas and feature restrictions. Review both cloud permission flags before moving the policy to any other profile.

```json
{
  "cloud_fallback": {
    "enabled": true,
    "allow_text": true,
    "remote": {
      "endpoint": "lab",
      "model": "org/text-v1",
      "tasks": ["text_summarize", "chat_completions", "content_enrich"]
    }
  }
}
```

Only the six text tasks in the [contract](../../contracts/openapi.yaml) are eligible. List each permitted task explicitly. A primary or fallback slot override blocks that task. Check the private routing preview for a single `remote` provider. Requests retain `source=cloud` and cloud token accounting. No public or local fallback, result caching or local GPU lock is used in this profile.

The server must accept OpenAI-compatible `POST /v1/chat/completions` with messages, model, max token count and optional streaming. Require HTTP 200, uncompressed JSON with a single text choice and a `stop` or `length` finish reason, or an SSE stream ending in `[DONE]`. Every JSON response or stream frame must identify the registered model. Limits are 1 MiB outbound, 4 MiB inbound and the shorter of the task deadline and 60 seconds.

Before admitting traffic, repeat the synthetic text, chat, enrichment and permission-revocation checks in [the local test](../../tests/parity/check_cpu_remote.py) against an approved test model. For recovery, pause submissions and restore the last approved registration together with its compatible release. Keep the original project, volumes and job keys. Recheck TLS and tenant permissions before reopening traffic. PostgreSQL and Valkey remain local services.

## Production release

The [startup command](../../tools/release/production-stack-up.sh) uses the installed files under `deploy/`, the private installation `.env`, and the matching `release.env` from Release. Run it from the installation root. The default Compose project name is `deploy`. On an existing host preserve its original project name with `COMPOSE_PROJECT` so the database and Ollama volumes stay attached.

| Input | Purpose |
|---|---|
| `deploy/compose/prod.yaml` | Extends `control.yaml` with four core workers. `web-console.yaml` adds the optional Console |
| `deploy/compose/inference.yaml` | Local Ollama, LLM and VLM workers |
| `deploy/compose/gpu.yaml` | NVIDIA GPU reservations |
| `release.env` | Full source commit and immutable application, PostgreSQL and Valkey image references |
| `.release-source` | Commit recorded at bundle installation |
| `releases/<commit>.env` | Verified application image references retained for role rollback |

The normal device profile enables `core` and `inference`. All twelve services must be present, running, and pinned by digest. The [release verifier](../../tools/lib/release.py) checks the resolved configuration in memory. Avoid logging resolved Compose output. Preflight is read-only.

```bash
cd /opt/babilus
./tools/release/production-stack-up.sh check
./tools/release/production-stack-up.sh compose ps
```

DGX Spark GB10 uses Ollama. The text and vision models come from the device profile and their `ollama_tag` in `config/models/registry.yaml`, by default `qwen3:30b-a3b` and `qwen3-vl:8b-instruct`. After selecting another text model, set the matching `OLLAMA_MODEL` in `.env`. Production Compose defaults `LLM_MOCK` and `VLM_MOCK` to `false` on both application roles and their workers. GB10 preflight rejects a mock on any of these services. The startup command checks existing weights. For a new device, provision weights explicitly before normal startup. The following preparation uses only the Ollama service and its persistent volume.

```bash
./tools/release/production-stack-up.sh compose up -d --no-build ollama
./tools/release/production-stack-up.sh compose exec -T ollama ollama pull qwen3:30b-a3b
./tools/release/production-stack-up.sh compose exec -T ollama ollama pull qwen3-vl:8b-instruct
```

No model is removed on startup. vLLM is an [optional service](../operations/runbook.md#vllm-migration-gb10--single-gpu). Image generation, speech, training and cloud credits are outside normal startup. For CPU-only development use the [local stack](../../README.md#quick-start-local-dev).

## Device layout

After `deploy/install/bootstrap.sh` (see `docs/deployment/fresh-install.md`):

```
/opt/babilus/
├── release.env               # Release artifact for this source commit
├── .release-source
├── releases/
├── .job-keys.env             # chmod 600, backed up separately
├── .console-keys.env         # optional, chmod 600, backed up separately
├── .env                      # chmod 600
├── config/
│   ├── providers/registry.yaml
│   ├── devices/profiles.yaml
│   ├── models/               # split bundle — see config/README.md
│   ├── prompts/catalog.yaml   # Default and locale instructions
│   ├── schemas/
│   └── tenants/
├── tools/                    # runtime bundle (install-model, vllm, weekly-train, …)
├── apps/training/            # weekly training pipeline
├── database/                 # schema/init.sql and migrations/
├── deploy/compose/           # Compose layers
├── cloudflared/              # runtime only — not in git clone
├── data/                     # models, datasets, face-index, voice-profiles
└── logs/
```

Validate config cross-references after edits in the source checkout.

```bash
./tools/ci/validate-config.sh
```

## Prerequisites

- Python 3.11+ with PyYAML available to `python3 -I`. For optional weekly dataset preparation, provide pip or the [pinned uv version](../../pyproject.toml) and access to the locked packages.

- Docker (+ **NVIDIA Container Toolkit** when `DEVICE_PROFILE` uses GPU)
- On-prem: Cloudflare Tunnel and/or Tailscale (optional for cloud VPS)

## First install

Download `release.env` from the approved versioned GitHub Release. Use a clean checkout of that exact commit. Bootstrap verifies the artifact before installing the device bundle. Prefix the bootstrap command with `BABILUS_INSTALL_TRAINING=true` only for hosts running weekly dataset preparation.

```bash
git clone https://github.com/Pirimera/babilus.git /tmp/babilus-setup
cd /tmp/babilus-setup
git checkout --detach "$RELEASE_SHA"
./deploy/install/bootstrap.sh /path/to/release.env
cd /opt/babilus
install -m 600 .env.example .env
# Set strong POSTGRES_PASSWORD and PLATFORM_ADMIN_KEY values.
# Configure the device profile, then provision weights as described above.
./tools/release/production-stack-up.sh check
./tools/release/production-stack-up.sh up
```

## Job key setup and upgrade

Fresh bootstrap creates `.job-keys.env`. Back it up separately from PostgreSQL. For an existing installation, stage the target release bundle and image references before running the [version 008 procedure](../operations/runbook.md#job-keys-and-version-008). Keep the old Valkey data available. Follow the [009 and 010 protocol switch](../operations/runbook.md#job-protocol-versions-009-and-010) before starting either role. This includes the callback receiver upgrade and queue rebuild.

## Upgrade the weekly dataset environment

Bootstrap and the deployment workflow refresh an existing training environment automatically. The weekly dataset job and the installer share `.runtime.lock`. A busy lock stops the second command. For a manual repair from the matching checkout, set `TARGET` to the device installation directory, stop the weekly timer and resume it after validation.

```bash
python3 tools/dev/sync-python.py training --environment "$TARGET/apps/training/.venv"
"$TARGET/apps/training/.venv/bin/python" -I -c 'import asyncpg, yaml, babilus_shared.models_bundle'
```

The bundle excludes local virtual environments and caches. The installer builds `babilus-shared` from the same checkout and installs it into `apps/training/.venv`. Repeat the sync after shared code changes, even if `uv.lock` is unchanged. Keep the weekly script and its environment on the same release. The [locked environment guide](../../tools/README.md#locked-python-environments) describes updates to the dependency set.

## Upgrade an existing prompt catalog

The gateway and vision workers read `config/prompts/catalog.yaml`. This file holds
the `default`, `tr`, `en`, and `ar` sections. New installs include it.

Before upgrading an installation that still uses separate prompt files, pause
catalog edits and back up the mounted `config/prompts/` directory. From the new
source checkout, use the locked tools environment on a **staged copy** of
that directory. Do this before running bootstrap, which copies packaged defaults.

```bash
python3 tools/dev/sync-python.py tools --dev
tools/.venv/bin/python tools/dev/migrate-prompt-catalog.py /path/to/staged/prompts
```

The command requires `default.yaml`, accepts optional locale files and refuses
to overwrite `catalog.yaml`. Verify the staged default and locale instructions.
Install the generated file in the mounted `config/prompts/` directory before
upgrading the gateway and workers together. Keep the old files in the backup
for rollback. Verify a localized preview in the admin console before resuming
edits.

## Upgrade media processing

Deploy the gateway, job consumer and all media workers together. Rebuild the
worker images with their shared modules. Face, OCR and VLM now accept a checked
`image_base64` input over the internal network. Combined thumbnail jobs reuse it.
The public vision API still takes `image_url`. Roll back the group together.
Older workers expect a URL and cannot consume the new payload.

Review the [media limits](../architecture/overview.md#medya-işleme-sınırları) and the
[environment template](../../.env.example). Keep the byte and pixel settings in
sync across processes. The gateway and consumer need access to the media store.
Every service blocks private destinations. For an internal store or callback,
list its exact trusted hostname in `SSRF_ALLOWED_HOSTS`. Check the hostname of
every redirect as well. Workers no longer read `SSRF_ALLOW_PRIVATE_URLS`. Replace
it with the exact hosts before upgrading. A redirect from HTTPS to HTTP fails.

Run the worker tests with FFmpeg for video and transform, eSpeak NG for speech
and Tesseract with English and Turkish data for OCR. Verify that an analysis of
a test image with several selected tasks issues one source GET. Cancel a second
request while processing, check the worker process group exits and verify
`/health` remains responsive.

For a single image, the OCR worker preserves the original resolution and allows
Tesseract 2.5 seconds per megapixel, with a minimum of 30 seconds and a maximum
of 90 seconds. PDF pages retain the 30-second limit per page. The overall
`IMAGE_INFERENCE_TIMEOUT_SECONDS` deadline still covers the entire request,
including decoding and all PDF pages. When testing large images, compare the
recognized text at full resolution and check for timeouts under concurrent load.

## Upgrade chat streaming

Ship the gateway, job consumer, shared worker modules, LLM worker and routing
catalog together. Enable `task_routing.sync.chat_completions.stream` and set
`task_routing.sync.text_rewrite.stream` to false in the mounted catalog. Verify
`GET /v1/admin/routing/effective` reports the new chat capability. The internal
`POST /infer/stream` endpoint must be reachable from the gateway.

Disable response buffering on the chat proxy. Test with a streaming client
that displays data events immediately. Verify a content delta arrives before
generation finishes, then cancel another request and check the worker connection
and the GPU lease. Track `babilus_chat_first_content_ms` and
`babilus_chat_stream_duration_ms` separately. A missing `[DONE]` means the
stream was interrupted. Roll back the gateway, worker and catalog together.

## Upgrade routing and administration

Stage the active provider catalog and `models/routing.yaml` together. Preserve any
local overrides by applying them to a copy of the new files. Check the model
families, task capabilities and model-specific `use` lists with
`./tools/ci/validate-config.sh`. The speech provider now declares its fixed
`espeak-ng` engine. Remove the old `audio_tts.primary` selection. Move the
optional labels and moderation fallback into `vision_analyze.fallback`.
Omit it if cloud fallback was disabled. Review any duplicate rewrite and
generation targets. On Ollama, the registry entry of a selected model names
the required tag, such as `qwen3:32b` for `qwen3-32b`. Copy the
[added registry fields](../../config/README.md#models-split-bundle) for models your site uses. On vLLM, the
served name must match the selected model ID.

Upgrade the admin client, its proxy, the gateway, the job consumer and workers
together. All three catalog PUTs require the `revision` from the draft's GET.
Use a shared writable Linux volume supporting directory locks and atomic
renames. Verify a stale draft gets HTTP 409 and an invalid model leaves the
previous preview unchanged before reopening catalog edits.

## Deploy flow

[CI](../../.github/workflows/ci.yml) has read-only repository access. The [change selector](../../tools/ci/scope.py) checks the entire push or PR merge diff, including deletions and both sides of renames. Unknown inputs or an unavailable base expand the checks. A newer update cancels stale checks on the same PR.

| Event | Checks and effects |
| --- | --- |
| Push to `main` | Lint, configuration and affected source tests. Gateway integration uses temporary PostgreSQL and Valkey sockets. Shared control-plane changes also run Rust regressions on fresh and upgraded stores, unless they [already passed on the same Git tree](#release-reuse). No container builds or publication. |
| PR targeting `main` | Affected tests, clean Python image tests and affected AMD64/ARM64 builds and scans. Rust image inputs trigger [native checks](../../.github/workflows/rust-images.yml). Nothing is published. |
| Documentation alone | Source attribution, dependency, secret, whitespace and contributor checks. Pack prompts and bundled license notices are runtime inputs. |
| Other branch push | No separate push run. Open a PR to run checks against `main`. |

1. Start [Release](../../.github/workflows/release.yml) manually on `main` or push a version tag such as `v1.2.3` or `v1.2.3-rc.1` at the current tip of `main`. Protect release tags and review changes to workflow files. Release checks every role and can [reuse verified work](#release-reuse). [Trivy](../../tools/ci/scan-images.sh) blocks HIGH and CRITICAL findings on either architecture, including unfixed findings. CI keeps native layouts for one day. Release also retains newly assembled and scanned layouts for one day. After checks pass, the publishing job verifies the index, copies both platforms and attestations to GHCR and compares the digest for both commit tags. The manifest pins independent gateway and consumer references.
2. Native startup jobs verify the published images and a portable CPU installation on AMD64 and ARM64 with temporary credentials, fresh databases and no GPU reservation. Wait for the entire Release run to succeed and record its numeric run ID. [Portable signing](portable.md) is optional. Publication alone gives no device approval.
3. Download the signed assets on an operator-controlled host. Follow the [portable procedure](portable.md) for a new site. For an existing checkout, verify the matching commit and manifest before using the [production commands](#production-release). The following checks describe the NVIDIA stack.
4. The device checks the full service set and pulls exact images. It starts PostgreSQL without recreating it and checks the schema before switching application roles. Follow the [migration runbook](../operations/runbook.md#postgresql-schema-and-policy-upgrades) on a pending version.
5. The device checks all required services, a boolean `ready=true`, the local Ollama model and one synthetic request through [the local worker](../../packages/babilus-runtime/src/lib.rs) under its normal GPU lock. A mock, missing output or cloud response fails verification. Diagnose a failed release before reopening traffic.

The production command leaves unrelated services in place. Ollama is pinned in Compose. The release manifest pins 14 image roles, including `POSTGRES_IMAGE` and `VALKEY_IMAGE`. The release verifier checks the resolved references and inspects the running stores alongside the gateway and consumer. An older manifest without both store fields is accepted only as an installed reference for upgrade checks or as the source of a single application role rollback.

The [PostgreSQL](../../deploy/images/postgres/Dockerfile) and [Valkey](../../deploy/images/valkey/Dockerfile) recipes start from pinned upstream images. The [CI stores](../../tools/ci/stores/compose.yml) build disposable copies. CI separately scans both architectures of each release image before publication. Verify anonymous access to the digest-pinned store images. A changed image digest can recreate a store during a full update. Follow the [store upgrade and rollback procedure](../operations/runbook.md#postgresql-and-valkey-image-upgrades) before deploying store updates.

The optional [Console](../../apps/console/README.md) uses one credential-free Nginx image. Its sign-in page and `/status` share the same private origin. Status reads only the aggregate gateway, storage and queue state. The Console listener requires a session for detailed readiness and admin operations. Follow [Console accounts](../operations/runbook.md#console-accounts) for the keyring and allowed browser origins.

For an existing installation, follow [the retirement procedure](../operations/runbook.md#retire-the-old-operations-console). A new manifest has no `OPS_CONSOLE_IMAGE`. The platform API and its independent access controls remain on the gateway port.

## Release reuse

A main push and a Release skip the control-plane checks when
[GitHub's own records](../../tools/ci/tested_tree.py) prove that they passed on the
same Git tree. The evidence is a successful `control-plane` job in a successful CI
run of this repository. It comes from a main push on the same commit or from the
merged pull request. A pull request run counts only if the merge commit that GitHub
signed and tested has the tree of the current commit. A branch that was behind
`main` has another tree, so the checks run again. Runs from forks and skipped jobs
never qualify. If a request fails or a fact is missing, the checks run. Clean Python image
tests, dependency audits, store checks and both native startup tests still run.

The planner compares the checkout to a successful ancestor Release from main
or a version tag. It checks the original manifest against its source revision.
Missing evidence or an unclassified build input causes a full rebuild. Use the
manual **fresh** option to rebuild all roles and repeat the control-plane tests,
including after base package updates or a failed rescan. A registry error or
a vulnerability blocks publication.

Each unchanged role keeps its original image revision and digest. Release
downloads that exact index from GHCR, verifies its digest, scans both architectures
and retags it only after the checks pass. The new release manifest binds all
roles to the new checkout. Intermediate OCI artifacts expire after one day.
Rerun the full workflow if a failed job needs expired artifacts.

## Rust control plane

The release manifest pins `babilus-rust-gateway` and `babilus-rust-job-consumer` from the same source. Both use [control.yaml](../../deploy/compose/control.yaml). The service entrypoints enforce the device profile, keyring and schema history. A historical manifest can be inventoried. Automatic updates reject a change from a Python role to Rust.

For an existing Python installation, plan an approved maintenance window. Inventory the actual roles and archive the matching release bundle, image digests, configuration, database backup and original job keyring. Rehearse the upgrade against restored copies first. Keep ingress closed, drain jobs and pending callbacks and stop both old writers. Follow the [schema procedure](../operations/runbook.md#postgresql-schema-and-policy-upgrades) from the matching source checkout. Preserve the project, storage and tenant configuration. Under the approved installation procedure, replace both roles together using the complete new bundle. Never mix entrypoints from different bundles.

Verify the resolved plan, both binaries with `--check`, container identities, readiness, tenant isolation and signed delivery before reopening traffic. To return to a Python release use its complete archived bundle and compatible schema under maintenance. If the old release cannot read the current schema, follow the rehearsed restore procedure with the matching database and keys. Account for writes since backup before restoring. Never edit schema history to permit a downgrade.

## Port binding

The launcher requires one TCP binding on `127.0.0.1` per published service. The gateway defaults to 3080. The optional Console uses the port selected in the profile, typically 3091. Select distinct host ports in the [deployment profile](../../deploy/profiles/README.md) and match the gateway port in any private proxy configuration. Workers and stores stay on the Compose network. The legacy `cloud.yaml` overlay adds no bindings. Preflight rejects wildcard and duplicate bindings.

## Cloudflare Tunnel

See `deploy/networking/cloudflared/config.yml.example`. Tunnel points to `http://127.0.0.1:3080`.

## Check image access on a device

The [release workflow](../../.github/workflows/release.yml) checks anonymous access to all release pins before signing. For an online installation use the signed package with a clean Docker configuration. If access fails, stop and verify package visibility with the publisher. For restricted sites use the [offline procedure](offline.md). No Actions runner or personal GitHub account is required on the host.

## Rollback

This command cannot select an image from before the [namespace change](namespace.md#roll-back).

Drain the role first. Select an archived Rust release verified against the current schema and protocol. Restore exactly one role at a time. The command validates that image against the current database, starts it with `--no-deps` and repeats the readiness and inference checks. The sibling role remains on its current image.

```bash
cd /opt/babilus
./tools/release/production-stack-up.sh rollback job-consumer "releases/$PREVIOUS_SHA.env"
```

For a gateway rollback pass `gateway` in place of `job-consumer`. The rollback affects the running container. The next full deployment uses its own release manifest. Keep the platform configuration, job keys and database intact. Source checkouts stay separate from the installation. Keep credentials in the private `.env` and `.job-keys.env` files.

## Schema 014 compatibility rehearsal

Use the [signed release procedure](portable.md) and a disposable copy of
the database. A host rollout requires separate authorization. Keep the
original keyring and a tested backup. Drain processing jobs and stop old
writers before applying 011–014. Keep synchronous metadata off initially.
Upgrade **both** consumers and gateways before enabling `capability.run`.
Check grants that may predate legal.clauses support. Require explicit
[dataset scope](../operations/runbook.md) before weekly exports.

1. Run the migration check with the original release and then the new one.
   From 010, expect pending 011, 012, 013 and 014. An interrupted migration
   must preserve the original ledger, job identities and delivery records.
2. After application check for an empty pending list. With a clean test
   tenant verify a denied request, an allowed quote and a signed delivery
   after consumer restart. Test both runtime combinations plus the mixed stage.
3. On failure close new grants and stop new submissions. Reconcile pending jobs
   and deliveries without changing signing keys. For application rollback
   require an image verified against the **same** migration ledger. An old
   010 image refuses 014. A staged portable package or a simulated switch does
   not prove database compatibility. Disable ledger writes and exports in a
   compatible build. Never remove ledger entries to permit a downgrade.

The [upgrade regression](../../tools/database/test_schema_migrations.py)
injects an error at migration 014 and verifies a clean retry. The
[handoff rehearsal](../../tests/e2e/check_rollback.py) checks a Rust admission
and Rust consumer recovery after restart. Both use synthetic data.
