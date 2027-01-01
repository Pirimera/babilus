# Install a portable Babilus release

Use this procedure for a **new Linux installation** or an upgrade of a site created with `babilus.pyz`. Keep existing checkout-based installations on their [current procedure](README.md#production-release). The two layouts have different project names, volume ownership and update paths.

| Profile | Host | Selected services |
| --- | --- | --- |
| `cpu-cloud` | Linux AMD64 or ARM64 | Gateway, job consumer, PostgreSQL and Valkey. The console is optional. |
| `cpu-remote` | Linux AMD64 or ARM64 | Same four services and an optional console, enabled by default. One operator-managed HTTPS model. |
| `nvidia-single` | Linux ARM64, DGX Spark GB10 | Eleven services including Ollama and local workers. Console adds a twelfth. |

## Before you run the installer

Use Bash, Linux core utilities, OpenSSH with `ssh-keygen -Y`, Python 3.11+ with PyYAML available in isolated mode, and Docker CLI with Compose. Use a local filesystem supporting symlinks, locking and atomic rename. Run as the site owner in a private directory. Keep that parent directory writable by the owner alone. Preparing a site requires no Git checkout, package manager or training environment. A running local Docker daemon is required for offline image checks.

Download `babilus.pyz`, `babilus.pyz.sha256` and `babilus.pyz.sig` from the approved [versioned release](https://github.com/Pirimera/babilus/releases) into a private directory, or obtain them from a trusted offline signer. Keep the previous signed artifact for recovery. Provision the [trusted launcher](../../deploy/install/babilusctl.py), expected commit and trusted public key independently of the downloaded release. Use a dedicated OpenSSH allowed signers file with one line per approved signing key, for example `babilus-release namespaces="babilus-release-v1" ssh-ed25519 <approved-public-key>`. Protect it and the launcher from writes by the artifact publisher.

## First run with Console

For a new online site, obtain a private `$HOME/babilus-trust` directory from your release administrator through an independent channel. It contains four files:

- Reviewed copies of [first_run.py](../../deploy/install/first_run.py) and [babilusctl.py](../../deploy/install/babilusctl.py).
- `allowed_signers` in the format above. Verify the key fingerprint with the administrator.
- `revision` containing the approved 40-character Git commit on one line.

Keep the download in a different directory. From that directory choose **one** command below. Use an unused site path under an existing private parent. Leave `COMPOSE_PROJECT` unset.

```bash
setup=(python3 -I "$HOME/babilus-trust/first_run.py")
site="$HOME/babilus-site"
"${setup[@]}" --profile cpu-cloud "$site"
# Or, with a private TLS model and the seven registration settings:
"${setup[@]}" --profile cpu-remote --remote-env "$HOME/private/model.env" "$site"
# Or, on DGX Spark GB10:
"${setup[@]}" --profile nvidia-single "$site"
```

The helper verifies the checksum, signature and revision, creates a separate project and private keyrings, and checks the Console-enabled configuration before selecting the new directory. It refuses an existing target. For a second isolated site choose distinct free ports with `--gateway-port 18080 --console-port 18091`. The default endpoints are loopback only. Preparation does not test port availability.

Follow the printed commands to start and verify. For an approved unattended first start, add `--start` to the **initial** command. This downloads images and starts containers. On GB10 it also retrieves both registered Ollama models. Review model licenses and disk needs before opting in. CPU cloud can start without inference credentials. Configure the [provider and grants](README.md#cpu-cloud) before using a model. CPU remote verifies the [registered server](README.md#cpu-remote) during startup.

After verification, run the printed [administrator setup](../operations/runbook.md#console-accounts) once in a private terminal. Visit `http://127.0.0.1:3091/` on the host, use the one-time token, set a password and enroll an authenticator. Check `/status` while signed out. Follow the [acceptance checklist](fresh-install.md) before admitting traffic.

If startup fails, keep the new site, project and keys. Use the printed launcher with `compose ps`, correct the reported issue, then run `check`, `up` and `verify-running` on that installation. Never repeat account setup to check readiness. It resets credentials.

## Manual verification

For manual installation, offline transfer or upgrades, set `CTL` to the trusted launcher's absolute path, `SIGNERS` to the trusted file and `REVISION` to the approved 40-character commit. From the artifact directory run the following commands.

```bash
python3 -I -c 'import sys, yaml; assert sys.version_info >= (3, 11)'
docker compose version
sha256sum -c babilus.pyz.sha256
candidate=(python3 -I "$CTL" --signers "$SIGNERS" --revision "$REVISION" --package "$PWD/babilus.pyz")
"${candidate[@]}" info
```

`babilusctl.py` verifies the detached `babilus.pyz.sig` with OpenSSH, checks the expected revision, then loads the exact verified copy. Never execute a downloaded archive directly or use its checksum as authorization. Do not trust a key bundled alongside a release.

Check the full source commit, profile, architecture, image digests and expected schema version. The package includes the Rust gateway and consumer image references, launcher, Compose files, configuration defaults and database scripts. For an internal mirror or disconnected site, follow the [offline transfer procedure](offline.md) before installing. It covers image archives, license checks and separately approved weights.

## GPU qualification outside a site

Use the signed candidate's [check-gpu and qualify-gpu commands](gpu-qualification.md) to assess dedicated AMD64 NVIDIA hardware. Neither command accepts a site path. The installation matrix above stays unchanged until hardware acceptance.

## Prepare a fresh site

Choose a new path with an existing parent. An empty target directory also works. For GB10, replace `cpu-cloud` with `nvidia-single` in the install command. The installer detects the host architecture.

```bash
SITE="$HOME/babilus-site"
"${candidate[@]}" install --profile cpu-cloud "$SITE"
launch="$SITE/current/tools/release/production-stack-up.sh"
"$launch" plan
"$launch" check
python3 -I "$SITE/current/tools/diagnostics/release_inventory.py" --table
```

For a private model, prepare the [seven registration settings](README.md#cpu-remote) in a regular, owner-only file outside the site. Use this command in place of the `cpu-cloud` install command above. Then run the same `plan` and `check` steps.

```bash
"${candidate[@]}" install --profile cpu-remote --remote-env "$HOME/private/model.env" "$SITE"
```

The installer copies the values into the site's protected `.env`. Keep both files private. Configure the tenant grants before sending text. The launcher verifies the model over TLS for `up` and `verify-running`. Signed activation, rollback and acceptance also require reachability. Staging preserves the site's registration. Keep a compatible previous release that understands this profile.

The preparation steps validate the resolved Compose configuration locally. They do not start containers, download images, apply migrations or test inference. Keep the launcher argument explicit. Calling it without arguments starts the stack.

| Site path | Owner and use |
| --- | --- |
| `.console-keys.env` | Optional Console keyring shared across releases. Keep mode `0600` and a separate backup. Restore a missing keyring before upgrading. |
| `.env` and `.job-keys.env` | Generated once with mode `0600`. Protect the admin key and database password. Securely back up the original job keyring separately from the database. |
| `deployment.json` and `.compose-project` | Saved profile, ports and unique project identity. Keep the project name stable so the correct named volumes are reused. Leave `COMPOSE_PROJECT` unset. |
| `config/` and `data/` | Site-owned catalogs, tenant files and local data. PostgreSQL uses a separate named volume. |
| `current` | Relative link to `releases/<commit>/`. Keep release files and their links intact. Review new catalog defaults in `current/defaults/config/`. |

Set `gateway_port` in `deployment.json` to change the default 3080. Use `"web_console_port": 3091` for Console and its `/status` page. New sites with Console selected get a private keyring and loopback origin. To enable Console later, follow [Console accounts](../operations/runbook.md#console-accounts) from the site root using the installer under `current/`. Keep a single definition of `CONSOLE_ORIGIN` matching the actual browser origin. Keep both ports on loopback. Use the saved profile with the launcher. Avoid additional `--profile` arguments. For catalog updates through the gateway, verify the application user (UID 1000 in the reference image) can write the intended [catalog directories](../../config/README.md) through the bind mount. Keep credentials outside those directories.

## Start only after operational approval

Arrange Docker Engine access. Online installations pull the public Babilus images anonymously. An operator-managed mirror may require separate credentials. For [CPU cloud](README.md#cpu-cloud), add an approved provider key to the site's private `.env` and prepare tenant policies. For [GB10](README.md#production-release), check NVIDIA support and provision both weights using the linked Ollama commands with `"$launch"` before manual startup. Offline GB10 sites use the verified read-only copy. Rerun `check` after changing settings. Never log resolved Compose data.

```bash
"$launch" check
"$launch" up
"$launch" verify-running
python3 -I "$SITE/current/tools/diagnostics/release_inventory.py" --observe "$(cat "$SITE/.compose-project")" --table
```

Sync tenant policy through the authenticated admin API before admitting traffic. Verify permitted and denied requests separately. CPU readiness needs no paid provider call.

## Upgrade a portable site

The signed in-place transition expects compatible service layouts. A package that still contains `OPS_CONSOLE_IMAGE` needs a planned offline migration. The installer stops before switching releases. Keep the original signed pair, site settings, project, stores and keyrings together. Follow [the retirement procedure](../operations/runbook.md#retire-the-old-operations-console) in the migration window. Never edit a signed package or run a new installation over an existing site.

A site installed before the namespace change cannot use this path. Follow [the transition guide](namespace.md#move-a-portable-site).

**D04 transition.** Direct archive execution is retired. `upgrade` is now an alias for `stage` and leaves `current` untouched. For a site prepared with the original format, retain and authenticate the exact original archive from its trusted release record. Obtain a detached signature on that archive through the release authority before using it as the previous version. Never sign files copied out of a running site.

Repeat the verification above from the new artifact directory. Set `SITE` to the installation directory, `PREVIOUS` to the previous archive's absolute path and `FROM_REVISION` to its approved full commit. Keep both signatures next to their corresponding archives. Each cutover command verifies both signatures and compares both installed directories to the signed files.

```bash
readlink "$SITE/current"
"${candidate[@]}" stage "$SITE"
pair=("${candidate[@]}" --previous "$PREVIOUS" --from-revision "$FROM_REVISION")
readlink "$SITE/current"
```

Review `$SITE/releases/$REVISION/defaults/config` against the previous defaults. Apply necessary catalog changes under review. Keep the original project, ports and profile for this transition. This path handles compatible Python releases with identical migration histories and Ollama pin. For changed schemas, follow the [migration procedure](../operations/runbook.md#postgresql-schema-and-policy-upgrades) separately. The portable switch never applies migrations or certifies compatibility across different schemas.

### Maintenance window

1. Start with one canary site. Preserve its inventory and record the original maintenance state. Keep ingress independently closed, including administrative retries and submissions. Hold other launchers and deployment jobs. Make sure the local Docker daemon has room for both image sets. Retain all rollback images.
2. With private platform admin authentication, call `POST /v1/admin/maintenance/drain?leave_maintenance_on=true`. Require `drained`, zero outstanding work and maintenance enabled. A timeout leaves maintenance enabled. Reconcile queued jobs, running claims and pending callbacks. Do not skip them.
3. Securely back up the database, Valkey, site settings and job keyring. Keep the keyring separate. Verify a restore on isolated volumes. Set `BACKUP` to the private database backup file and `BACKUP_SHA256` to its independently recorded digest. The installer checks bytes and permissions. Restore testing is an operator responsibility.
4. If PostgreSQL or Valkey digests differ, follow the [store rehearsal](../operations/runbook.md#postgresql-and-valkey-image-upgrades) for both directions. Only after successful rehearsals append `--stores-rehearsed` to the switch arguments below. `--ingress-closed` confirms the operator closed ingress. The command cannot determine the state of external load balancers.

```bash
switch_args=("$SITE" --ingress-closed --backup "$BACKUP" --backup-sha256 "$BACKUP_SHA256")
# After a successful store rehearsal only, use switch_args+=(--stores-rehearsed)
"${pair[@]}" activate "${switch_args[@]}"
cat "$SITE/.rollout.json"
```

Activation validates the running project, volumes, schema ledger, maintenance flag and outstanding work. It checks cached rollback images and runs the candidate gateway's read-only schema and key check. Online sites pull selected images before that check. Offline sites require both releases in the local cache. It stops the consumer and gateway and rechecks for work. Changed stores are updated under the rehearsal gate. Valkey must save successfully before replacement. The installer checks volume continuity, starts workers and console where selected, then gateway and consumer, and finally switches `current`. It leaves maintenance enabled.

### Verify or recover

Keep ingress closed. For `awaiting_acceptance`, temporarily clear maintenance via `POST /v1/admin/maintenance/enable` with `{"enabled":false}`. Run the command below to check running images and readiness. GB10 also probes local inference. The CPU path does not contact a cloud model.

```bash
"${pair[@]}" accept "$SITE" --ingress-closed
```

Before opening traffic or proceeding to another host, check authorized and denied routing, one synthetic job, usage and signed callback delivery. Record any unavailable or unfunded provider test as unverified. Restore the intended maintenance state. Archive `.rollout.json` privately after each attempt. It records the latest switch and elapsed replacement time. Measure end-to-end downtime from closing to reopening ingress separately.

If preparation fails, retain the selected release. If activation stops with `switching` or `recovery_required`, assume mixed containers. Keep admission closed and maintenance enabled. For failed acceptance or a later reversal, drain again and update the backup arguments. Use the **same ordered signed pair** for rollback, including when `current` still points to the old release.

```bash
"${pair[@]}" rollback "${switch_args[@]}"
```

Repeat the private readiness and `accept` procedure after rollback. No command restores older tenant policies or rewrites the database. If store health, schema, volume identities or original keys cannot be verified, stop and follow the [recovery runbook](../operations/runbook.md) with isolated restores. Never regenerate an existing keyring, delete persistent volumes or force the selector by hand.

## Build on a release host

The [builder](../../tools/release/build_bundle.py) consumes the full manifest with both Rust images from the same revision as the checkout. Release produces it after the two-architecture image scan and publish jobs. To reproduce packaging with a verified `release.env` and a fresh output directory, run from the matching checkout.

```bash
python3 -I tools/release/build_bundle.py "$(git rev-parse HEAD)" release.env dist
```

The builder reads an explicit list of committed files from Git. Local settings, tenant files, training code and virtual environments stay out. A local build does not establish scan results or grant release approval.

Release prepares `portable-<commit>` as an unsigned candidate. Native smoke tests use a throwaway signer. For release signing, administrators can configure the protected `portable-signing` environment with a dedicated noninteractive OpenSSH private key in `BABILUS_RELEASE_SIGNING_KEY` and its public line in `BABILUS_RELEASE_PUBLIC_KEY`. Restrict it to reviewed main releases and authorized version tags and require approval. Set the repository variable `BABILUS_SIGN_PORTABLE=true` to enable the signing job after both native runners succeed. The job downloads only the tested artifact and publishes a separate signed artifact. Never place keys in the repository.

Alternatively, an authorized offline signer may sign the verified candidate from a successful release after checking its revision and provenance. Keep the signing key outside the artifact directory.

```bash
ssh-keygen -Y sign -f "$SIGNING_KEY_PATH" -n babilus-release-v1 babilus.pyz
ssh-keygen -Y verify -f "$SIGNERS" -I babilus-release -n babilus-release-v1 -s babilus.pyz.sig < babilus.pyz
```
