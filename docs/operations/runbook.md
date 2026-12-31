# Runbook

On-call operations for Babilus on DGX Spark.

## Access

| Channel | URL / method | Who |
|---------|--------------|-----|
| Public API | Cloudflare Tunnel → gateway | Consumers |
| Console | Private HTTPS proxy → `http://127.0.0.1:3091/` | Personal account |
| System status | Same origin at `/status` | Anyone who can reach Console, without signing in |
| SSH | Tailscale | DevOps |

For [signed portable cutovers](../deployment/portable.md#upgrade-a-portable-site), keep the signed pair, original project, volume identities and keyring. A pending `.rollout.json` requires private verification or signed rollback. Keep ingress closed during recovery. The following store checks also apply when image digests change in an otherwise compatible release.

## PostgreSQL and Valkey image upgrades

The [release manifest](../deployment/README.md#deploy-flow) selects both store images. The first release with these fields kept PostgreSQL 16, Redis 7.4, the existing data paths and the same Compose project. It updated Alpine packages and used Alpine's `su-exec` to start the PostgreSQL server as `postgres`.

1. Before changing store digests, retain the matching previous bundle, manifest, image digests, Compose project name and volume identities. Check access to the two new packages and review changes to the server versions, UID, locale and persistence settings.
2. With admission paused and running jobs drained, take a PostgreSQL backup and a consistent Redis snapshot. Protect the existing job keyring separately. Record the migration history, collation, pending job IDs and queue order privately. Preserve the Redis data volume across container recreation.
3. Rehearse the upgrade and rollback on isolated copies. Verify a fresh schema, restore both backups into empty volumes, and test reopening copies of the existing data. Check server ownership, collation and ordering, job leases, pending jobs and the Redis maintenance flag. Resolve any [schema or protocol migration](#postgresql-schema-and-policy-upgrades) separately.
4. During the approved maintenance window use the matching release bundle. Verify the active digests, readiness and queue contents before reopening admission. Never remove the original volumes or regenerate keys.
5. If startup fails, keep admission paused. For compatible data and schema versions restore the complete previous bundle and manifest against the preserved volumes. A single gateway or consumer rollback leaves both stores unchanged. If data formats changed, restore coordinated backups on separate volumes and reconcile subsequent writes before resuming service.

### From Redis 7.4 to Valkey 8.1

The store runs [Valkey](../decisions/0003-valkey.md). Treat the change from Redis as a store change and follow the steps above, including the rehearsal on a copy.

1. Before the switch, confirm that the Redis container has a volume at `/data` and record its name. Save a snapshot and copy `dump.rdb` to the protected backup location.
2. On first start the new image converts `dump.rdb` and logs `Converted the Redis 7.4 snapshot`. The original stays next to it as `dump.rdb.redis-7.4`. Queue entries, the maintenance flag, counters and expiry times are kept. Only snapshots are converted. A site that enabled append-only files must turn them off and save a snapshot first.
3. If the log says `Cannot convert the Redis 7.4 snapshot`, the original is unchanged and the service does not start. Keep admission closed and roll back.
4. Verify that `valkey-cli INFO server` reports `valkey_version`, the volume name is unchanged and `platform:maintenance_mode` is still `true`. Compare queued jobs with PostgreSQL.
5. To roll back, save a snapshot and start the previous image on the same volume. Redis 7.4 opens the Valkey 8.1 snapshot directly, so writes made in between are kept. Do not copy `dump.rdb.redis-7.4` back, because it lacks those writes.
6. After acceptance, delete `dump.rdb.redis-7.4` once the rollback window has closed. It contains the same private state as the backup.

### From the `redis` service to `valkey`

Releases before this rename ran the store as the Compose service `redis`, with an anonymous volume. The new service is `valkey` with the named volume `valkey_data`. Compose would otherwise start it empty beside the old container. The portable `switch` command refuses this change, because the old service is not in the new plan. Use these steps in a maintenance window.

1. Stop the job consumer, let running jobs finish, then stop the gateway.
2. Copy the data. The script saves a snapshot, stops the old container and never writes to its volume.

   ```bash
   bash tools/database/copy-queue-volume.sh OLD_REDIS_CONTAINER COMPOSE_PROJECT NEW_VALKEY_IMAGE
   ```

3. Start the new release. Compare `valkey-cli --raw ZCARD queue:jobs:v2:normal` with the queued jobs in PostgreSQL.
4. To roll back, stop the new gateway, consumer and `valkey`, then start the previous release. PostgreSQL holds the jobs. The previous consumer repairs queue entries written in between when it starts.
5. After acceptance, remove the old container. Keep its volume until the rollback window has closed.

### From PostgreSQL 16 to 19

[PostgreSQL 19](../decisions/0004-postgresql-19.md) keeps its files in `19/docker` on the existing volume. The PostgreSQL 16 files stay unchanged beside them. The new image refuses to start until the data has been copied. Follow the steps above and rehearse on a copy of the volume first.

1. Free at least twice the database size on the Docker disk. Take a tested backup on a separate volume.
2. Close ingress, enable maintenance, drain jobs and stop the gateway and consumer. Leave PostgreSQL 16 running. Nothing may write to it from here on.
3. Pull the new image by digest and run the copy from the release checkout. The script needs only access to Docker.

   ```bash
   bash tools/database/upgrade-postgres.sh OLD_CONTAINER NEW_POSTGRES_IMAGE
   ```

   It restores roles, grants and data and compares every row on both servers. If it fails, the old files are unchanged. Fix the cause and run it again. A 12 GB database took about three minutes on a DGX Spark.
4. Start the new release's `postgres` service on the same volume. Check `SHOW server_version`, the schema version, grants and collation. Then start the other services.
5. To roll back, stop the new server and start the previous release. PostgreSQL 16 opens its original files. Jobs, policies and usage written after step 2 are missing there, so decide before reopening admission.
6. After acceptance and a new tested backup, the PostgreSQL 16 files can be removed. Delete only the old entries at the volume root and keep `19/`.

The guarded portable rollout replaces containers and does not copy data. Prepare the volume first with admission closed.

## PostgreSQL schema and policy upgrades

**Upgrading from schema 010.** Read the [014 compatibility rehearsal](../deployment/README.md#schema-014-compatibility-rehearsal).
Versions 011–014 add run records, per-attempt delivery checks, outcome events and
retention rules. Use a matching gateway and consumer. Keep `BABILUS_RUN_LEDGER=0`
until retention is configured. Review existing grants for newly supported
capabilities and the new export requirements before enabling the timer.

**Upgrading to schema 015.** This migration adds tables for provider model
lists, favorites and model downloads. It changes no existing data. Apply it with the numbered migrations and
replace the gateway and consumer together. An image built for 014 refuses 015,
so an application rollback needs an image with the same migration history.
The gateway then contacts each provider with a configured key on startup and
every six hours to read its model list. Remove the provider key to stop that
request. Copy `models/library.yaml` from the release defaults to the site's
`config/` directory to show the suggested local models.

**Upgrading to schema 016.** This migration adds two empty tables for console
accounts and sessions. It changes no existing data. Replace the gateway and
consumer together. An image built for 015 refuses 016, so an application rollback
needs an image with the same migration history. The console listener stays closed
until it is [configured](#console-accounts).

**Upgrading to schema 017.** This migration adds two empty tables for application
access and three empty columns on `jobs`. Existing jobs stay without an
application, so only the tenant key reaches them. Tenant keys and policies do not
change. The migration locks `jobs` while it adds the columns and
an index, so large tables take longer. Replace
the gateway and consumer together. An image built for 016 refuses 017, so an
application rollback needs an image with the same migration history or the backup
taken before the upgrade. Restoring that backup loses later writes, including
application keys. Do not combine this upgrade with the
[namespace change](../deployment/namespace.md). Once 017 is applied, renaming the
database back no longer restores the old release. Finish the namespace change on
schema 016 and close its rollback window first.

**Upgrading to schema 018.** This migration adds four empty tables for stored
comparisons and changes no existing data. Replace the gateway and consumer
together. An image built for 017 refuses 018, so an application rollback needs an
image with the same migration history or the backup taken before the upgrade.
Restoring that backup loses later writes. An active comparison resumes with the
new gateway. It can also be cancelled first on the console's
[Comparisons page](../../apps/console/README.md#comparisons).

**Upgrading to schema 019.** This migration adds three empty tables for glossary
versions, the active version of each workspace and the version each job keeps. It
changes no existing data, and no workspace requires a glossary until an
administrator [selects one](../development/capability-api.md#kurum-sözlüğü). Replace
the gateway and consumer together before granting `publishing.proofread` 0.2.0. An
older image refuses the new schema, so an application rollback needs an image with
the same migration history or the backup taken before the upgrade. To stop using
the terminology check without a rollback, revoke the 0.2.0 grant. Version 0.1.0
does not read a glossary.

**Stored glossary comparisons on schema 019.** This feature stores the selected
version in the existing comparison plan. It needs no database migration. Update
the console and gateway together. Before rolling back to a gateway without
stored terminology checks, finish or cancel active 0.2.0 comparisons. Older
consoles cannot interpret the new findings. Leave the reports in place and use
a matching console and gateway to review them. Check that callback receivers
accept the additional rejection codes before updating the consumer.

**Before an upgrade that includes 009 or 010**, read the [protocol switch](#job-protocol-versions-009-and-010) before running the commands below. If the upgrade also includes 008, follow [the job key preparation steps](#job-keys-and-version-008). Keep the existing Redis instance available until the migration finishes.

The gateway and job consumer require the migration history included in their image. An empty database starts from [the current schema](../../database/schema/init.sql). An existing database needs the [numbered migrations](../../database/migrations/). Run maintenance utilities from a secure checkout of the exact target revision, with Python 3.11. Supply `DATABASE_URL` through the private operator environment and load the original `JOB_SECRET_KEYS` and `JOB_SECRET_ACTIVE_VERSION`. Supply `VALKEY_URL` for legacy secret migration and queue rebuild. Keep stores private. The service images contain only Rust binaries.

```bash
python3 tools/dev/sync-python.py tools --dev
tools/.venv/bin/python -m tools.database.migrations --check
```

The check is read-only. Exit code 0 means the ledger matches. A pending list exits 1. A conflict or invalid identity also exits 1 and lists the affected tenant IDs without printing credentials. Confirm ownership and correct the source policy before retrying. Preserve all rows. Never edit a migration already recorded in the ledger.

For a pending upgrade, take a tested backup and stop policy writes from older processes. During the switch to version 006 keep the old gateway and consumer out of service until the new processes own authentication. A legacy process can still use its previous Redis index. Run the approved change explicitly.

```bash
tools/.venv/bin/python -m tools.database.migrations --apply
tools/.venv/bin/python -m tools.database.migrations --check
```

The runner serializes upgrades, repeats the ownership checks under a writer lock and commits SQL plus checksums together. On failure the transaction rolls back. After a successful upgrade use a release that understands the recorded version. The deployment workflow checks the schema before starting the target release. It leaves pending upgrades for an explicit operator action.

The application never executes schema changes on startup.

Version 006 derives a unique credential digest from the policy document. If a key belongs to another tenant the API returns HTTP 409 with `POLICY_KEY_CONFLICT`. A policy update is durable even when Redis is down. The next successful lookup validates the stored revision and restores the cache. Tenant requests still need Redis for rate limiting. Verify `ready=true`, a successful request with a current test credential and HTTP 401 with its revoked predecessor.

Version 007 adds `jobs.queued_at`. Drain active work and stop older gateway and consumer instances before upgrading. Both roles require the new ledger. An older writer can requeue jobs without resetting the timestamp. Existing rows keep an unknown timestamp until they re-enter the queue. They remain claimable. The queue percentiles and wait histograms omit unknown intervals. Check the schema and restart both roles from the same release.

### Job keys and version 008

1. Use the target release bundle and its `deploy/install/init-job-keys.py` in the installation directory. Fresh bootstrap initializes `.job-keys.env`. **Only for an installation still on 007 or earlier that has never used these keys**, run `python3 deploy/install/init-job-keys.py .` once from that directory. On a restore, recover the original file before bootstrap. A new key with the old name cannot recover existing data.
2. Keep the file private (mode `0600`). Back it up separately from the database. The gateway and consumer read it through Compose. Keep these settings out of the shared `.env`. Avoid printing resolved Compose configuration. The device needs the same keyring for migration, admission and delivery.
3. Pause submissions, retries and new claims. Let active work finish and stop all old gateway and consumer processes. Back up PostgreSQL and Redis. Keep the original Redis instance running. Confirm `VALKEY_URL` selects the same database as the previous consumer. Run the [check, apply and check commands](#postgresql-schema-and-policy-upgrades) above with the new image. Run the numbered SQL through this runner so it also performs the encrypted import.
4. The read-only check detects processing jobs and pending versions. Apply checks the legacy values under the jobs lock. Processing jobs, conflicting secrets, invalid credentials, a queued callback without its secret or an unavailable legacy store block the upgrade. Restore the missing data or reconcile with the receiver, then retry. A failure rolls back the schema, rows and ledger together. The importer leaves Redis untouched. Let old `job:callback_secret:*` entries expire.
5. Check the schema again. For releases that include 009 continue with the [protocol switch](#job-protocol-versions-009-and-010) before restarting either role. Confirm a test job's signed delivery. Review failed and unconfirmed jobs with the receiver before retrying. The migration sends no callbacks. An expired failed job needs a replacement secret through `POST /v1/admin/jobs/{job_id}/requeue`. After new writes, use only releases compatible with the installed ledger and job protocol.

**Rotation.** `JOB_SECRET_KEYS` is a JSON object mapping version names to base64-encoded 32-byte keys. Add a fresh key under a new name, distribute the expanded keyring to both roles, then change `JOB_SECRET_ACTIVE_VERSION` and recreate both services. Preserve every version referenced by `jobs.admission_key_version`, `job_callback_secrets.key_version` or `job_deliveries.key_version` and retain the matching backup keys. Production `--check` verifies the configuration and referenced version names on a current schema. It cannot detect different key material stored under an old name.

**Retries.** For a given tenant and idempotency key, preserve the original input URLs including query strings, options, priority, callback URL and signing secret. A matching request returns the current job. HTTP 409 `IDEMPOTENCY_CONFLICT` means the input changed or the original admission cannot be verified, including jobs created before 008. Check the original job by ID before starting any distinct operation. An admin replacement changes delivery for the new attempt only.

Queued and processing jobs retain their encrypted keys. Cancellation and confirmed delivery of a successful job remove the delivery key. Failed jobs and unconfirmed successful deliveries have a retry window of `CALLBACK_SECRET_TTL_SECONDS` (default seven days). The import preserves a shorter remaining Redis lifetime for these jobs. The consumer refuses unsigned delivery.

### Retire the old operations console

1. Save the old release, manifest, project, private settings, job and Console keyrings, and a verified backup. Confirm private admin access and a working personal administrator account. If necessary, set up [Console accounts](#console-accounts) first. Keep the endpoint private.
2. Select one `web_console_port` and remove the legacy `console_port` setting. Check the target profile, browser origin and immutable image references. The previous release is only a reference for the upgrade. Use the [portable procedure](../deployment/portable.md) for signed installations.
3. In an approved window, drain traffic and use the **previous** project's Compose files and project name to stop and remove only the `ops-console` container. The new launcher rejects a leftover container, including a stopped one. Keep stores and volumes. Retire the old private proxy mapping (usually port 3090) under a separately approved access change. Do not forward that address to a privileged proxy.
4. Start and verify the target release. Confirm `/status` works without cookies, anonymous `/ready` on Console returns 401, and a personal account can open Overview and Jobs. Check that the retired service and old route are absent. If verification fails, keep ingress closed and restore the complete previous release with its project, settings and keyrings. Keep the shared-key proxy inaccessible.

### Console accounts

The [Console](../../apps/console/README.md) and its status page use one image and one origin. The gateway's optional Console listener uses port 3082 on the Compose network. The platform key keeps working on the gateway port. Console never receives that key. Keep access private. A sign-in-free status page does not require internet exposure.

1. Run `python3 deploy/install/init-console-keys.py` in the installation directory. It creates `.console-keys.env` with mode `0600` and keeps an existing file. Back it up separately from the database. Without this key nobody can sign in, and every account needs a new setup token.
2. Set `CONSOLE_ORIGIN` in `.env` to the exact addresses browsers use, separated by commas. Use HTTPS, or HTTP on loopback for an SSH port forward. Add `"web_console_port": 3091` to the [deployment profile](../../deploy/profiles/README.md). Run the release check and start the stack with that profile. The check fails when the origin or key is missing.
3. Create the first administrator. The token works once and expires after 24 hours. Treat it like a password.

   ```bash
   ./tools/release/production-stack-up.sh compose exec gateway babilus-gateway console-setup USERNAME
   ```

4. Open the console, choose **Set up an account with a token** and paste the token. A link ending in `#setup=TOKEN` opens the same page. Add the account to an authenticator app, choose a password, then sign in with the next code.

The same command replaces the credentials of an existing user, keeps the role and ends open sessions. Use it when the last administrator loses a device. It refuses a disabled user.

Automatic session and health checks leave the 30-minute idle timeout unchanged.

The console port is bound to loopback. Publish it inside the tailnet with `tailscale serve --bg --https=443 http://127.0.0.1:3091`, after checking `tailscale serve status` for existing entries. Never use Tailscale Funnel. To undo it, run `tailscale serve --https=443 off`. For recovery without Tailscale, forward port 3091 over SSH and list `http://localhost:3091` in `CONSOLE_ORIGIN`.

The console proxy takes the client address from the last `X-Forwarded-For` entry, which Tailscale Serve sets, and overwrites `X-Real-IP`. Sign-in limits and audit records use that address. Someone with a shell on the host can forge it, which weakens the per-address limit but not the per-user limit. Ten attempts per user and 60 per address are allowed in five minutes. Codes depend on the server clock, so check time synchronization when valid codes fail.

To rotate the key, add a new version to `CONSOLE_SECRET_KEYS`, set `CONSOLE_SECRET_ACTIVE_VERSION` and recreate the gateway. Existing users keep the old version until their next reset. Remove a version only when no `console_users.totp_key_version` refers to it.

To close the listener, clear `CONSOLE_ORIGIN` and recreate the gateway. Accounts stay in the database.

### Application access

In the [console](../../apps/console/README.md#applications), sign in as an administrator and choose **Applications** and the workspace. **Create and show key** and **Issue new key** show the value once. The API follows the same rules.

For the [review agent](../development/capability-api.md#sınırlandırılmış-inceleme-ajanı), require `agent.publishing.review@0.1.0` in both the workspace policy and application permissions. Grant only the task versions needed for the intended budget. The brief permission allows a one-step run. Both task permissions allow up to two steps and also permit the existing standalone calls and workflow. Check `agent.step` events by run ID. Removing the agent permission from either level blocks new agent steps while leaving the underlying task grants intact.

For [MCP access](../development/mcp.md), set the exact direction in the full workspace policy and the matching application record. Keep incoming catalog access and outgoing discovery separate. Require a live application key and the operator's local opt-in. Confirm the matching `mcp.authorize` audit events and check that the opposite direction is still denied. Revoking either grant stops subsequent checks. Stop any earlier local adapter that relied on startup flags alone.

For the [brief and proofread workflow](../development/capability-api.md#uygulama-ile-iş-akışı), review both `capability.publishing.brief@0.1.0` and `capability.publishing.proofread@0.2.0` on the application record and in the full workspace policy. The two grants also allow standalone calls. An existing application with both grants can use the new endpoint after upgrading the gateway. No database change or new secret is required. Test with approved sources and check the two `workflow.step` events under the same workflow run ID. To stop the workflow for one application, withdraw either grant from its record. This also stops the corresponding single call. To preserve both single calls while reverting the endpoint, roll back to the previous compatible gateway release.

Give each application its own record instead of sharing the tenant key. An application key reads, cancels and retries only the jobs it created. The tenant key keeps its rights and sees jobs created without an application record. It does not see application jobs. Use the platform key or a console administrator for these operations. See the [decision record](../decisions/0007-application-access.md) for the limits.

1. List the task and capability names the application needs, for example `content_enrich` or `capability.evidence.quote@1.0.0`. Group names such as `text` are rejected. A name the tenant policy does not grant stays closed.
2. Create the record. The response shows the secret once. Store it in the application's secret store and keep it out of shell history, tickets and logs.

   ```bash
   curl -fsS -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' \
     "$BABILUS_URL/v1/admin/tenants/demo/access" \
     --data '{"name": "Example app", "permissions": ["content_enrich"]}'
   ```

3. Confirm one request with the new key before removing the tenant key from that application. Jobs created with the tenant key stay with the tenant key, so let them finish first. An idempotency key repeated after the change creates a new job.

**Rotate.** `POST .../access/{access_id}/rotate` returns a new secret. The old one works for 24 hours, or for `overlap_seconds` between 0 and 604800. Deploy the new secret, then check `last_used_at` of the old one with `GET .../access`. Accepted jobs continue after the old secret expires. A second rotation during the overlap returns 409 `ROTATION_IN_PROGRESS`.

**A leaked secret.** Rotate first, then `DELETE .../access/{access_id}/secrets/{secret_id}` for the leaked one. New requests fail with 401. Queued jobs accepted with that secret fail when claimed, running jobs stop at the next lease renewal and pending callbacks are held back. Review these jobs before `POST /v1/admin/jobs/{job_id}/requeue`, which releases a job from the revoked secret.

**Stop an application.** `PATCH .../access/{access_id}` with `{"disabled": true}` stops it until you set `false`. `DELETE .../access/{access_id}` is final. Both stop queued and running jobs and callbacks of that application only. A callback blocked for long enough uses up its attempts, so check failed deliveries after enabling an application again.

Changes appear in the audit log as `access.*` with the record ID and never contain a secret.

### Job protocol versions 009 and 010

[009](../../database/migrations/009_job_execution.sql) introduces admission order, execution and lease IDs, usage events and durable callback deliveries. [010](../../database/migrations/010_retry_metering.sql) retains measured cloud tokens across retries. The gateway and consumer must agree on both versions. Historical jobs receive a stable rank in creation and ID order. Historical totals and deliveries are never reconstructed from a result.

1. Close external traffic independently of maintenance mode. Pause submissions, administrative retries and maintenance jobs. Drain the old sender while the old receiver still accepts its messages. Check running work and unresolved callbacks separately on an older release. The new drain counts queued and processing jobs plus pending deliveries in PostgreSQL. A timeout leaves maintenance enabled. Record the original state.
2. Stop older consumers and gateway processes. Verify no active jobs remain in `processing`. On the new release a normal consumer shutdown stops claiming, waits up to `JOB_SHUTDOWN_SECONDS` (120 by default) for active jobs and lets an active delivery finish. Keep the Compose grace period at least 35 seconds longer. A killed process leaves ownership to expire. Check that detached inference has actually stopped before resuming.
3. Back up the database and Redis and preserve all key versions separately. Upgrade the receiver first. Verify the signature over the exact bytes before accepting `delivery_id` and `run_id`. A duplicate with an unchanged digest must acknowledge once applied. Conflicting bodies must fail. Verify the [shared examples](../../contracts/test-vectors/callback-vectors.json) and test a lost acknowledgement.
4. With writers stopped, run the [schema check, explicit apply and second check](#postgresql-schema-and-policy-upgrades). Retain the existing Redis database through any 008 import. A current ledger must report version 14. Review the reconciliation report below and run the [priority queue rebuild](#full-priority-queue-rebuild). Compare queued counts with PostgreSQL.
5. Keep ingress closed, clear maintenance to permit `ready=true`, start the compatible pair and [verify the release](../deployment/README.md#production-release). With an isolated test tenant check real inference, a signed job, a lost acknowledgement, one usage record per run and a single application at the receiver. Restore the intended maintenance state before reopening ingress. If the host started in maintenance, keep ingress closed.
6. A failed database transaction leaves the previous ledger intact. To resume that release also restore its receiver, configuration and queue. After a committed upgrade preserve all new rows and deploy only a [compatible pinned release](../deployment/README.md#production-release). Reverting an image alone cannot undo the protocol upgrade.

### Callback recovery

Run the reports from the maintenance checkout with the private database environment. These reports contain identifiers and state. Keep them private. The first command flags missing or expired credentials and unconfirmed historical results. Confirm each with the receiver. The second lists exhausted deliveries. Neither schedules work.

```bash
tools/.venv/bin/python -m tools.database.deliveries --reconcile
tools/.venv/bin/python -m tools.database.deliveries
```

The sender retries after 1, 3 and 10 seconds. A lost process leaves a 60-second claim. The next sender signs the same stored bytes with a fresh timestamp. Pending events keep their own encrypted signing material across a manual rerun. A successful delivery removes its snapshot. An exhausted snapshot becomes eligible for removal after expiry or replacement of its run. Never log payloads, URLs, signatures or credentials.

From the installed release directory, after resolving the receiver error, set `DELIVERY_ID` to a single exhausted event UUID. Only a current run with an unexpired credential and a retained signing snapshot can be scheduled again. Verify the status on the job and at the receiver. This command resets the delivery attempt count and does not call the model. A job requeue creates a separate run.

```bash
./tools/release/production-stack-up.sh compose run --rm --no-deps job-consumer --retry-delivery "$DELIVERY_ID"
```

## Collect process metrics

Scrape each running replica directly with `GET /metrics`. Use the platform admin bearer token from protected collector configuration. If `OPS_REQUIRE_TAILSCALE` is enabled, use the existing trusted identity path. Keep both targets private and avoid logging headers. The consumer has no public ingress, API docs or host port mapping.

| Process | Address | Expected label |
|---|---|---|
| Gateway | `gateway:3080` on the service network | `component="gateway"` |
| Consumer | `job-consumer:3081` on the production service network | `component="job_consumer"` |

A standalone consumer or development container listens on its own loopback interface by default. Use a different `JOB_METRICS_PORT` for each process sharing a network namespace. Production Compose binds inside the private container network. The target must be reachable from the collector in that network. With multiple replicas, configure target discovery per instance so successive samples come from the same process.

Verify HTTP 401 without credentials, then HTTP 200 and `babilus_process_info` with the expected label. Counters reset when a process restarts. The gateway omits the scrape operation from [request timings](../../packages/babilus-runtime/src/operations.rs). A single HTTP measurement for `runBriefProofreadWorkflow` covers the entire workflow. Use the audit records for individual steps. A successful scrape reports the exporter's availability. Monitor `/ready` on the gateway and queue progress separately.

For either runtime on schema 010, run the [read-only latency report](../../deploy/diagnostics/job-latency.sql) in a read-only database session. Use comparable 24-hour windows and report both sample counts. It measures successful jobs with valid timestamps and completed deliveries including retries. A requeued job retains only its latest timestamps. Check failed jobs separately. A null percentile means no eligible sample. The oldest queued job and pending delivery include earlier windows. Investigate a nonzero count with missing or negative age as a timestamp problem.

The [Rust rehearsal](../../apps/gateway/README.md) exposes the same chat workload counters. Its consumer also exports `babilus_delivery_attempt_ms` for individual delivery attempts. Use the SQL report for total delivery time including backoff.

### Diagnose job failures

The Rust services expose `babilus_job_failures_total` on their private metrics endpoints. Check the change in each counter over the incident window. For example, this query separates gateway rejections, execution failures and delivery attempts.

```promql
sum by (component, phase, category) (increase(babilus_job_failures_total[15m]))
```

| Phase | What increments the counter |
|---|---|
| `submit` | A rejected `POST /v1/jobs/submit`. Authentication and request parsing are included. An accepted job awaiting queue repair keeps its 202. |
| `retry` | The consumer committed a failed attempt back to the queue. |
| `failed` | The consumer committed a terminal execution failure. A stale lease cannot report either committed transition. |
| `callback` | One failed send attempt, including a missing signing key. An exhausted delivery contributes once for its last attempt. Check `babilus_callback_deliveries_total` for exhaustion. |

| Category | First check |
|---|---|
| `admission` | Idempotency conflict, maintenance, disabled capability or unavailable store. Check the HTTP code and dependency health. |
| `authorization` | HTTP 401/403 or a tenant or task permission revoked before execution. Check the current policy. |
| `input` | Invalid submission, queued options or source media. Validate the input using synthetic data. |
| `capacity` | HTTP 429, including rate and daily quota limits. Consult GPU and queue metrics separately. |
| `model` | Inference timeout, unavailable provider or explicit worker failure. Check provider health. |
| `schema` | A result failed decoding or validation. For a failed vision job any invalid subtask output selects this class. |
| `delivery` | Check callback reachability and [delivery state](#callback-recovery). Inference may already have succeeded. |
| `internal` | No known classification. Investigate the service without forwarding raw exceptions or job data. |

Each new `Job rejected` failure has an `error_code` in job status, the signed callback, the `job_failure` log and this counter. Older failures may lack a code. Receivers should accept new codes as general rejections. Other failures have no `error_code` label. Group final rejections by reason with this query.

```promql
sum by (error_code) (increase(babilus_job_failures_total{phase="failed",error_code!=""}[15m]))
```

| Code | First check |
|---|---|
| `SOURCE_URL_REJECTED` | The URL or a redirect breaks an address rule, or the host did not resolve at job start. The code does not say which. If the same source works at other times, check DNS on the consumer. |
| `SOURCE_FORBIDDEN` | The source answered 401 or 403. Check expired signed URLs, hotlink rules and rate protection at the source. |
| `SOURCE_NOT_FOUND` | The source answered 404 or 410. Check whether the job was submitted before the file was published. |
| `SOURCE_HTTP_ERROR` | Another unusable status. 408, 429 and 5xx are retried instead and have no code. |
| `MEDIA_TYPE_UNSUPPORTED` | A video, a web page or another unsupported format. A PDF is accepted only when every task is `text`. |
| `MEDIA_TOO_LARGE` | Over 32 MiB. Size is checked first, so a large video reports this code. |
| `MEDIA_PIXEL_LIMIT_EXCEEDED` | Over 50 million pixels across all frames. |
| `MEDIA_INVALID` | Damaged, incomplete or undecodable content, or a compressed HTTP response. |
| `JOB_INPUT_INVALID` | Check the stored task and input against the current contract. |
| `JOB_ACCESS_DENIED` | Check tenant and application permissions before requeueing. |
| `WORKER_FAILED` | The worker reported a permanent failure. Check its private logs. |
| `WORKER_RESPONSE_INVALID` | Check the worker response format and schema version. |

These are per-process observations. A single job can have several attempts. Use PostgreSQL for durable counts, interrupted leases and reconciliation. For a specific `Job rejected` response, correlate the server-generated job ID and time with the consumer's private `job_failure` log. It includes the attempt, phase, category and rejection code. The category stays out of polling and signed callback bodies. No output contains the source address, host, file name or response body. Keep job IDs out of metric labels.

### Chat workload

Collect seven uninterrupted days from the Rust gateways. Keep one time series per replica. Check target coverage and process restarts before aggregating. Use these PromQL queries over the same window. Retain only aggregated values. The measurements require no prompts, responses, URLs, credentials, tenant IDs or request IDs.

```promql
sum by (mode, result) (increase(babilus_chat_requests_total[7d]))
sum by (mode, upper) (increase(babilus_chat_concurrency_total[7d]))
sum by (mode, part, upper) (increase(babilus_chat_token_lengths_total[7d]))
sum by (status) (increase(babilus_gateway_duration_ms_count{operation="chatCompletions"}[7d]))
histogram_quantile(0.95, sum by (le) (increase(babilus_gateway_application_ms_bucket{operation="chatCompletions",status="2xx"}[7d])))
```

The [chat counters](../../packages/babilus-runtime/src/operations.rs) start after access checks. The HTTP histogram also includes early rejections. A streamed HTTP 200 can end with an application error. Use the result counter for completion and cancellation rates. Token bands cover reported or estimated counts when available. Each `upper` band is exclusive of the previous band and inclusive of its upper bound. `more` includes larger values. Concurrency is sampled on entry per process across both modes. Do not sum per-process peaks or treat a band as an exact peak. Inspect the busiest periods by instance and validate peak load separately before sizing the [device comparison](../../tests/performance/device.py). Incomplete coverage leaves production sizing and traffic cutover open. The [Rust upgrade](../deployment/README.md#rust-control-plane) allows isolated development to proceed.

#### Offline seven-day report

[workload.py](../../tests/performance/workload.py) reads standard input and needs only Python 3.11. Run it from the checkout on the collector. It opens no network connections and accepts no credentials. Supply the text body of **one successful gateway scrape** to `capture`. It emits a single JSON line containing numeric collection metadata, the declared runtime and fixed chat counters. Discard raw scrapes and keep the output private.

Give each expected gateway a stable ordinal from 1 through `N`. Set `GENERATION` to a positive ordinal that changes whenever the supervisor detects a restart or instance replacement. The exporter has no start time and counter decreases alone cannot detect every restart. If restart history is unavailable, coverage cannot be verified.

Use a shared schedule across replicas. `SLOT` is the scheduled UTC Unix second of the successful poll. Start with `SLOT=START` and repeat at 60-second intervals up to and including `START + 604800`. Keep exactly one line per slot per replica in time order. Skip a failed scrape and start a fresh window. Never forward-fill counters. The first sample establishes the baseline, leaving 10,080 one-minute deltas per replica.

```bash
umask 077
# Run for each successful scrape, with the response body on standard input.
python3 tests/performance/workload.py --runtime rust capture \
  --replica "$REPLICA" --generation "$GENERATION" --at "$SLOT" \
  >> "$PRIVATE_DIR/gateway-$REPLICA.jsonl"

# After seven days, concatenate only the files from this window.
cat "$PRIVATE_DIR"/gateway-*.jsonl |
  python3 tests/performance/workload.py --runtime rust report \
    --replicas "$N" --start "$START" --step 60 > "$PRIVATE_DIR/week.json"
```

Check both exit statuses. Each file belongs to a single replica and window. Use a separate directory and `--runtime rust` for a Rust run. A custom step must evenly divide a day and be at most 300 seconds. The report fails on missing or duplicate samples, mixed runtimes, counter resets, inconsistent distributions or no completed chat traffic.

`daily_admitted` counts requests whose outcome was recorded in each successive 24-hour window. `modes` contains JSON and SSE outcome counts, per-request concurrency bands and token bands. `replicas` reports the highest observed concurrency band separately from the interval with the most outcomes. `http_2xx_p95` gives the histogram range containing p95 for duration and application time. The lower bound is exclusive and the upper bound inclusive. A null end indicates an open bound.

A complete window still needs a check against expected business cycles, replica coverage, unusually quiet days and peak demand. The counters provide marginal distributions. They cannot identify the language mix, reproduce a joint workload or resolve a 5% change within one latency bucket. Keep the [paired performance trials](../../tests/README.md) and the [job latency report](../../deploy/diagnostics/job-latency.sql) separate from this sizing input.

## Result cache upgrade

Deploy the gateway and job consumer together. Stop older replicas from serving
requests before checking usage. Old result keys expire on their existing TTLs.
No Valkey flush or database migration is needed. Historical job results and
usage totals are preserved. Expect a cold text cache and additional vision
inference when the same image URL is submitted repeatedly.

With a dedicated test tenant and a fixed cloud route, submit a unique summary
twice with the same locale and options. Both successful requests count toward
the daily quota. Only the first adds provider tokens. The second keeps the
original source and model and reports `usage.meter=cache` with zero new tokens.
Changing the locale must cause a new provider request. On a single forced
request use the boolean `options.no_cache=true` to bypass reads and writes.
For queued jobs use distinct idempotency keys when exercising distinct runs.
A repeated job ID retrieves the existing job.

## Health checks

The release launcher sets `BABILUS_HEALTH_WORKERS` from the selected deployment
profile. Compare the health report with the planned services, even when a
container is missing. A failed probe of an expected worker remains `down`.
CPU profiles issue no worker probes. Bare gateways without a plan retain the
legacy probe list. This setting only affects monitoring.

The administrator report separates [GPU activity and dedicated memory](gpu-telemetry.md). If the host exposes only the NVIDIA model name, check the optional sample path and freshness before interpreting an absent reading. A measured zero indicates an idle GPU.

```bash
curl http://127.0.0.1:3080/health          # liveness
curl http://127.0.0.1:3080/ready           # readiness + GPU
curl -H "Authorization: Bearer $ADMIN_KEY" \
  http://127.0.0.1:3080/v1/admin/health/detail
```

### Check a sample job

Readiness checks dependencies. To verify the full path, follow one authorized synthetic job with the same tenant credential from HTTP 202 to `GET /v1/jobs/{job_id}`. Confirm `status=completed`, validate its expected output and check `callback_delivery.state=delivered` and the signature at the receiver. Investigate a failed job, an exhausted callback or a timeout separately. Replaying inference can duplicate work.

The [isolated comparison](../../tests/e2e/check_job_diagnostics.py) does this locally with disposable stores, a fixed model response and a loopback receiver. After the [test setup](../../tests/README.md#çalıştırma), run it from the checkout.

```bash
tools/.venv/bin/python -m tests.e2e.check_job_diagnostics
```

### Check configuration

Config cross-reference validation (repo or `/opt/babilus` after bootstrap):

```bash
./tools/ci/validate-config.sh
```

## Common incidents

### Gateway not ready

1. Check containers: `./tools/release/production-stack-up.sh compose ps`
2. Check gateway logs: `./tools/release/production-stack-up.sh compose logs gateway --tail 100`
3. Verify Valkey/PostgreSQL: `./tools/release/production-stack-up.sh compose logs valkey postgres`

### GPU busy / queue backlog

1. Console → Jobs
2. Check the actual physical device for each group against `gpu_mutex.device_by_group` in [the active profile](../../config/devices/profiles.yaml). Use separate ordinals only after pinning workers accordingly. `single_heavy` serializes all heavy groups.
3. New heavy work requires Valkey and a PostgreSQL session advisory lock. Use session affinity for this connection. A missing Valkey key alone cannot release a live session. Check `babilus_gpu_mutex_wait_ms` and `babilus_gpu_lease_events_total` before restarting anything.
4. The gateway and job consumer order heavy requests together on each physical GPU.
   Interactive local text gets a 15-second head start. Jobs already waiting longer
   than that retain precedence over incoming text. Running inference is never
   interrupted to make room. Interactive text waits for up to half the remaining
   request budget, bounded to 5–25 seconds and capped by the original deadline.
   Queued text and background evaluations retain the shorter 5–15 second limit.
   Inspect the wait histogram by component, group and status. A rise in timeouts
   with no model calls points to admission pressure. Check the report's consistency
   status even on HTTP 200.
5. Both processes must run the updated version to observe the same order.
   The two Valkey sorted sets per device contain random request IDs and times.
   Disconnected waiters are removed on cancellation or after two seconds without
   a heartbeat. A cleanup error increments the `wait_cleanup_failed` lease event.
   Roll back both processes together. The temporary sets expire without a migration.
6. A simultaneous loss of both stores or inference that continues after its caller dies can outlive these locks. Confirm the device and workers are idle before reopening traffic. Never clear a live owner's key manually.

### Stuck queued jobs (DB queued, Valkey empty)

Jobs remain `queued` in PostgreSQL while the consumer is idle and clients time out.

1. Check both stores. Startup and periodic [repair](../../packages/babilus-runtime/src/consumer.rs) add missing sorted-set members in admission order. Periodic repair defaults to a 60-second interval and a minimum job age of 300 seconds.
2. To repair a single queued job immediately, call `POST /v1/jobs/{job_id}/ensure-enqueued` with its tenant API key.
3. Review `./tools/release/production-stack-up.sh compose logs --tail 50 job-consumer` and check for recovered jobs. If inference already finished, follow [callback recovery](#callback-recovery).

### Full priority queue rebuild

Use the maintenance checkout and environment described in [schema upgrades](#postgresql-schema-and-policy-upgrades) after the switch from lists to sorted sets or a loss of Redis state. Keep external submissions and administrative changes paused. Stop all consumers, finish active work and verify that no jobs remain in `processing`. Check the current schema before applying the rebuild.

```bash
tools/.venv/bin/python -m tools.database.migrations --check
tools/.venv/bin/python -m tools.database.rebuild_queue --apply
```

Compare the reported count with the PostgreSQL count of queued jobs before resuming. The command builds private expiring lanes, checks their counts and switches all four priority lanes together. A concurrent writer or active job aborts the rebuild. Older list keys are never read. Startup and periodic repairs fill missing entries without changing admission order. They are safe to repeat.

### Weekly dataset preparation

Schema 014 requires explicit dataset scope. Set `TRAINING_TENANT_ID` for one
authorized tenant and `TRAINING_TASK` for one task. Without a tenant the timer
skips export. Require both tenant flags `training.export` and
`training.export.<task>` through policy sync. An explicit training_feedback or task denial also blocks export. A custodian must separately
authorize individual feedback rows with a finite `training_until` timestamp.
Old rows default to no consent. Only rows under 30 days old qualify. Exports
use a tenant-specific directory. Remove old unscoped datasets from use.
Disable the timer and quarantine previous files and derivatives on withdrawal.
Revoke the flag or clear the row timestamp before preparing a fresh dataset.
Database revocation cannot recall files already copied.

For outcome analysis, use `evaluation_events($1)` with the authorized tenant
ID on a private operator connection. This requires current task and outcome
grants, `capability.evaluation` and a separate per-event `evaluation_until`.
Clear this timestamp for withdrawal. No feedback API can set either timestamp.
Exclude pending deliveries. Schedule `purge_capability_history($1)` per tenant
after reviewing holds and backups. It removes runs, attempts and outcomes
older than 30 days and defers pending deliveries. Job records, delivery bodies,
legacy feedback, backups and exports require separate retention review.
Rollback by disabling exports and ledger writes on compatible images.
Keep the migration ledger and keyring intact.

The weekly timer runs [weekly-train.sh](../../tools/models/weekly-train.sh) with `AUTO_PROMOTE=false` using `apps/training/.venv/bin/python`. [Prepare this environment during upgrades](../deployment/README.md#upgrade-the-weekly-dataset-environment). It leaves maintenance mode unchanged. The task defaults to `text_rewrite`. Review `dataset-manifest.json` for eligible pairs and `feedback-metrics.json` for historical ratings. Neither file authorizes a model release.

Manual promotion returns HTTP 409 for registered models and records `model.promote_rejected`. Keep the current model selection until a trusted training and evaluation path can verify the loaded weights. Do not edit Redis pointers to bypass this protection.

### Capabilities that fail closed

- `image.generate` and `voice.clone` return 503. A running process can still report a missing engine on `/ready`.
- Speech synthesis requires eSpeak NG and `TTS_MOCK=false`. A profile stores a language preference. The engine cannot reproduce reference audio.
- Embeddings require `LLM_MOCK=false`, `EMBED_MOCK=false` and a local model with the configured vector size. An invalid vector returns 503. Keep the configured dimension aligned with the consuming index.

### Rollback deploy

See [deployment guide](../deployment/README.md#rollback).

### Local text transport

`LOCAL_TEXT_TRANSPORT` in `.env` selects how local text requests travel. `worker` is the
default and uses `llm-service`. `direct` lets the gateway and job consumer call Ollama
or vLLM themselves. Do not use `direct` on a production site before the
[acceptance criteria](../architecture/local-text-engines.md#acceptance-criteria) pass,
including the real engine checks and a rehearsed rollback.

To switch in an approved maintenance window:

1. Set `LOCAL_TEXT_TRANSPORT=direct` in `.env`. Leave `llm-service` running.
2. If `OLLAMA_URL` is set, confirm that this server has the text model. `llm-service`
   always uses the local `ollama` container, but `direct` follows `OLLAMA_URL`.
3. Run `./tools/release/production-stack-up.sh check`. It stops if the gateway and job
   consumer have different engine settings.
4. Run `./tools/release/production-stack-up.sh up`, then `verify-running`. Both send a
   short synthetic request through the selected transport.

To go back, set `LOCAL_TEXT_TRANSPORT=worker` and repeat steps 3 and 4. No image, database
or queued job changes. Always recreate both roles together. A gateway and job consumer
with different settings would send queued text to another engine.

### vLLM migration (GB10 / single GPU)

Ollama stays the default engine. The optional `vllm-llm` service runs models that
publishers offer only as safetensors, for example the official Bilge models. The
release command does not start it. Enabling it on a site is a separate operator step:

```bash
docker compose -p babilus-vllm --env-file .env -f deploy/compose/vllm.yaml --profile vllm up -d vllm-llm
```

The pinned image is about 10 GB. The service joins the `deploy_internal` network. Set
`VLLM_NETWORK` when the site uses another project name. It publishes no port and
starts without a model, so this step claims no GPU memory.

1. For a repository that needs approval, an authorized person accepts the license on
   Hugging Face with the organization's account. Put a read-only token of that account
   in `.env` as `HF_TOKEN` and repeat the command above.
2. Open the console's catalog page. Download the model. An interrupted download
   continues with the next attempt.
3. Choose the model under **vLLM server** and press **start**.

Starting unloads idle Ollama models and holds the text GPU until the model answers a
short synthetic request. On a single-GPU device all local inference is unavailable
meanwhile, and tasks use their permitted fallback. Plan several minutes for a large
model and do it outside busy hours. The server refuses to start when too little memory
is free. On unified memory it leaves 8 GiB for the system. It then reserves the
weights plus a fixed context of 6 GiB. Ollama models load again in the remaining
memory, so check that the default text model still fits.

`llm-service` sends a model ID such as `vllm:publisher/name` to this server and never
answers it with another model. Routing accepts the ID after it is added to
`models/registry.yaml`. After a restart of the service or device, start the model again
from the console. Until then its tasks use their fallback.

`LLM_ENGINE` selects the engine for all other text models. `ollama` is the default.
`vllm` is strict: if the server is unavailable, the request fails in the worker and the
gateway tries the next permitted route. The worker never substitutes Ollama. `auto` uses
vLLM when its `/v1/models` list contains the requested model and Ollama otherwise. To undo a switch to `vllm`,
set `LLM_ENGINE=ollama` and recreate `gateway`, `job-consumer` and `llm-service`. The
release command accepts only `ollama` on the default GB10 profile.

`VLLM_SERVER_URL` is the only vLLM address, for example `http://vllm-llm:8000`. The
console and text requests both use it. Remove an older `VLLM_LLM_URL` from `.env`. The
release check stops if the two point to different servers.

To stop, press **stop** in the console. To remove the service, run the same compose
command with `down`. Downloaded models stay in the `vllm_data` volume.

### Vision on vLLM (GB10)

Image labels and moderation can run on the separate `vllm-vlm` service instead of
Ollama. The release starts it with the stack when the deployment profile selects it.
Text and embeddings stay on Ollama.

1. Copy [nvidia-single.json](../../deploy/profiles/nvidia-single.json) to a private file
   and add `"vision_engine": "vllm"`.
2. Download the model while the old stack serves traffic. The files are about 11 GB.
   The script checks each size and SHA-256 and starts nothing.

   ```bash
   bash tools/models/install-vision-model.sh COMPOSE_PROJECT
   ```

3. Run `./tools/release/production-stack-up.sh check --profile FILE`, then `up` with the
   same profile. The server needs several minutes to load. It starts
   only with 25 GB of free memory and then uses about 20 GB.
4. Analyze a synthetic image and check that `vlm-service` answers.

`VLM_ENGINE` is strict. If the server is down, the request fails in the worker and the
gateway uses the permitted cloud fallback, if any. It never falls back to Ollama.

`VISION_CONCURRENCY` lets that many vision requests of one process share the GPU lease,
because vLLM answers them in one batch. Each additional request must be first in
the device queue before it can join. This lets the batch drain when interactive
text takes precedence, even across processes. The 20-second limit on new joins
still applies. With Ollama the value stays 1.

For queued `recognize` and `recognize_and_transform` jobs the 60-second media
deadline starts when an image slot is free. At most `VISION_CONCURRENCY + 1`
images per process hold slots. A queued VLM call can wait up to 150 seconds
for the device so the previous batch can drain. The 120-second worker
deadline starts after admission. The consumer renews the job lease and checks
access while waiting. Interactive requests keep their original deadlines.

When investigating retries, compare the consumer's
`babilus_gpu_mutex_wait_ms` histogram for group C with the engine's running
and waiting counts. One long generation can hold a batch open even when
the engine reports no waiters. For labels, vLLM receives a JSON schema for
at most 15 entries and a 768-token output limit. An incomplete response still
fails validation. Moderation uses its own output contract.

To go back, use the previous profile and run `up`, then stop the unused server with
`docker stop`. The Ollama vision model must still be installed.

### Speech service

Add `"speech": true` to the deployment profile. The release then starts `tts-service`
with eSpeak NG on the CPU. The tenant still needs the `tts` feature. Image generation has
no engine and training only prepares datasets, so neither has a profile setting.
## Alerts (target)

| Signal | Threshold | Action |
|--------|-----------|--------|
| `/ready` false | > 2 min | Restart gateway, check GPU |
| Queue depth | > 500 | Scale review, check stuck jobs |
| Inference error rate | > 5% | Check worker logs, cloud fallback |

## Log locations

The optional [private log relay](service-logs.md) supplies operational summaries
to Console. Keep the Docker daemon socket out of the application containers.

- Container logs: `./tools/release/production-stack-up.sh compose logs <service>`
- Device: `/opt/babilus/logs/`

## Security

- No inbound firewall rules — tunnel egress only
- Rotate `PLATFORM_ADMIN_KEY` via tüketici admin + policy sync
- PII/secrets masked in logs; enable debug only for incident response
