# Transition to the Babilus namespace

The source tree, images, settings, storage defaults and callback headers now use
one name. An installation made by an earlier release, including v0.1.0, keeps its
old names on disk and in PostgreSQL. **Do not install a newer release over it
before you complete these steps.** No alias or automatic migration exists.

Rehearse the whole procedure on a copy first. Each live step needs the approval
described in the [runbook](../operations/runbook.md) and
[device checklist](../operations/device-security.md).

## What changes together

`OLD` is the previous lowercase name. It is also the database user of the running
PostgreSQL container, so you can read it there. `OLD^^` is its uppercase form.

| Area | Before | After | If you miss it |
| --- | --- | --- | --- |
| PostgreSQL role and database | `$OLD` | `babilus` | The gateway and consumer stop at `unavailable at stores`. No data changes. |
| Other login roles | `${OLD}_*`, such as `${OLD}_runtime` | `babilus_*` | A `DATABASE_URL` with the new role name is refused. |
| Job and console keys | Original files | The same files, copied | **Startup can succeed with wrong keys.** See [the warning](#keep-the-original-keys). |
| Settings in `.env` | `${OLD^^}_*` | `BABILUS_*` | Old names are ignored without an error. For example, the run ledger turns off. |
| Extra Compose files of the site | Old settings, paths and `DATABASE_URL` | New names in the same places | They override `.env`, so the services keep the old values. |
| Installation directory | `/opt/$OLD` | `/opt/babilus` | Bootstrap creates a second, empty site with new keys. |
| Host paths in `.env` | `/host/root/opt/$OLD` | `/host/root/opt/babilus` | Disk metrics disappear. |
| Callback headers | `X-<Old>-Timestamp`, `X-<Old>-Signature` | `X-Babilus-Timestamp`, `X-Babilus-Signature` | Receivers reject every delivery. Retries run out. |
| Metrics | `${OLD}_*` | `babilus_*` | Dashboards show no data and alerts stay silent. |
| Commands in containers | `/usr/local/bin/$OLD-*` | `/usr/local/bin/babilus-*` | Older images cannot start with the new Compose files. |
| systemd units | `$OLD-weekly-train.*`, paths in `cloudflared.service` | `babilus-weekly-train.*`, new paths | Two timers run, or the tunnel fails at its next restart. |
| Package signature | identity `$OLD-release`, namespace `$OLD-release-v1` | `babilus-release`, `babilus-release-v1` | The new launcher rejects packages signed before the change. |
| Release repository settings | `${OLD^^}_SIGN_PORTABLE`, `${OLD^^}_RELEASE_*` | `BABILUS_SIGN_PORTABLE`, `BABILUS_RELEASE_*` | The signing job is skipped. |
| Python and Rust imports | `${OLD}_shared`, `$OLD-*` crates | `babilus_shared`, `babilus-*` | Local extensions fail to import or build. |

These do not change: the Compose project name, the volume names
`postgres_data` and `valkey_data`, the queue and lock keys in Valkey, migration
files and their checksums, the key derivation, console sessions, and the callback
signature over the same bytes. Keep the project name you already use. The names in
the examples, such as `babilus-cpu`, would start empty volumes. Cached results use
a new prefix, so the first requests are computed again and the old entries expire.

**Never run old and new control-plane services together.** The PostgreSQL advisory
lock for the GPU and the channel that announces configuration changes have new
names. The two releases would not see each other there.

## Keep the original keys

Every new installation names its first job key `v1`. If bootstrap creates new keys
and you then attach the old database, `--check` passes, because it compares key
names and not key material. All services look healthy and console sessions still
work. Pending callbacks can no longer be decrypted, so they end as `exhausted`,
and repeated submissions fail with `IDEMPOTENCY_CONFLICT`. Copy `.env`,
`.job-keys.env` and `.console-keys.env` **before** you run bootstrap. Bootstrap
creates no keys when `.env` exists. Compare the checksums afterwards.

If the site already ran with wrong keys, stop the gateway and the consumer, put
the original files back and start again. Then send each exhausted callback with
[`--retry-delivery`](../operations/runbook.md). Jobs accepted under the wrong keys
have the opposite problem, so keep that key file until you have handled them.

## Move a checkout installation

These steps apply to a site that already runs both Rust services. Move an older
Python site to an [archived Rust release](README.md#rust-control-plane) first.

1. **Record.** Use the site's own tools to save the inventory. Note the Compose
   project, volumes, image digests, schema version, job counts, timers, tunnel
   configuration and receivers.

   ```bash
   PG=CONTAINER_NAME_OF_POSTGRES
   OLD="$(docker exec "$PG" printenv POSTGRES_USER)"
   export COMPOSE_PROJECT="$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$PG")"
   ```

2. **Prepare receivers.** Deploy receivers that accept either pair of header
   names and verify the signature in the same way. The signed bytes and the
   secret stay the same. A delivery that is already pending is sent with the new
   headers after the switch.
3. **Drain and stop.** Close ingress, enable maintenance and drain jobs and
   callbacks. Stop the old consumer, then the gateway. Stop the weekly timer.
   Back up PostgreSQL, the queue store, `.env` and the key files. Test the
   restore on separate volumes. Take a full backup and test it before the
   window as well, because its duration decides most of the downtime.

   Maintenance answers new jobs with 503 `MAINTENANCE_MODE`. Queued jobs stay in
   the queue and run after the switch. The consumer finishes its current job
   within the stop timeout. A job that is cut off runs again after its lease ends.
4. **Copy the site.** Keep the old directory for rollback. Only `data/` moves.
   Stop the remaining services that mount it first, but leave PostgreSQL and the
   queue store running.

   ```bash
   test ! -e /opt/babilus
   sudo install -d -o "$USER" -g "$(id -gn)" /opt/babilus
   sudo tar -C "/opt/$OLD" --exclude=./data --exclude=./apps/training/.venv -cf - . | sudo tar -C /opt/babilus -xpf -
   sudo mv "/opt/$OLD/data" /opt/babilus/data
   cd /opt/babilus
   sudo cmp "/opt/$OLD/.job-keys.env" .job-keys.env
   ```

5. **Rename settings.** Name every file that holds settings or paths, including
   extra Compose files of the site. The last command prints only the words that
   contain the old name, not whole lines, because a line can hold a password. It
   must print nothing except names outside this change, such as a host name.

   ```bash
   files=(.env cloudflared/config.yml)
   sudo sed -i -E "s/\b${OLD^^}_/BABILUS_/g; s#\bopt/$OLD\b#opt/babilus#g" "${files[@]}"
   sudo grep -noiE "[a-z0-9_/.]{0,20}$OLD[a-z0-9_/.]{0,20}" "${files[@]}"
   ```

   Edit `DATABASE_URL` by hand where a file sets it. Its role and database names
   change and its password stays.

6. **Upgrade the stores.** From v0.1.0, first move
   [Redis to Valkey](../operations/runbook.md#from-the-redis-service-to-valkey)
   and [PostgreSQL 16 to 19](../operations/runbook.md#from-postgresql-16-to-19)
   from the new checkout. Both scripts read the old names from the containers.
   Do this before the next step, because the PostgreSQL copy needs the old role.
   Set `PG` to the container that now runs PostgreSQL 19.
7. **Rename the database.** Run this script from the new checkout. It renames the
   database, its role and the roles that extend the name, such as
   `${OLD}_runtime`, in one transaction. Rows, owners, grants and SCRAM passwords
   stay. A role with an MD5 password loses it and needs `ALTER ROLE ... PASSWORD`
   with its existing value.

   ```bash
   bash tools/database/rename-database.sh "$PG" "$OLD" babilus
   ```

   If a client is still connected, the script lists it and changes nothing. Stop
   that client and run the script again.
8. **Migrate the schema.** Run the
   [check, apply and check commands](../operations/runbook.md#postgresql-schema-and-policy-upgrades)
   with the new role and database in `DATABASE_URL`. v0.1.0 has schema 014.
9. **Install the bundle.** Run `deploy/install/bootstrap.sh` from the new checkout
   with the approved `release.env`. If the installed manifest pins images from
   before the public registry name, bootstrap stops with
   `Invalid immutable image reference`. In that case move `release.env` and
   `releases/` out of the **new** directory. Do this only after you confirmed in
   step 1 that both Rust roles were running. Then delete links in `scripts/` that
   no longer resolve.
10. **Check and start.** Keep the same project and profile.

    ```bash
    sudo cmp "/opt/$OLD/.job-keys.env" .job-keys.env
    ./tools/release/production-stack-up.sh check
    docker exec CONTAINER_NAME_OF_VALKEY valkey-cli SET platform:maintenance_mode false
    ./tools/release/production-stack-up.sh up
    ```

    Maintenance mode is stored in Valkey and survives the switch. The gateway is
    not ready while it is on, and `up` waits for a ready gateway. Turn it off only
    while ingress is still closed. Queued jobs start as soon as the consumer runs.

11. **Switch the host.** Disable the old weekly units before you enable the new
    ones. Install the new `cloudflared.service`, then restart the tunnel. Keep
    the tunnel name, host name, operating system user and Tailscale tags. If you
    adopt the new tags, add them to the access rules and test a second session
    before you remove the old ones. The example rules also name an operating
    system user. Copying them unchanged can end SSH access. After you rerun
    host hardening, verify SSH before you remove the old drop-in file.
12. **Verify.** Compare the row counts with step 1. Test an allowed and a denied
    request, one job, usage, and one signed callback that was **created before**
    the switch if you kept any. Update dashboards and alerts. Then reopen ingress.

A development checkout with a `postgres_data` volume needs steps 5 and 7 too.

A site can also run a release from its own source directory with an extra Compose
file, without `/opt/$OLD`. Then skip steps 4 and 9. Prepare the new source
directory next to the old one, copy `.env`, the key files and the extra Compose
file into it, and apply step 5 there. **Do not use `up` from step 10.** The
launcher loads only the Compose files of its profile, so the settings in the extra
file would be missing. Use `check` for the release files and start the services
with the site's own command, which names the extra file. The Compose files mount
`/opt/babilus`. Without that directory, the health page reports no tunnel files.
Site scripts that name the old role, database or commands need the same change
before you use them again.

## Move a portable site

The guarded `activate` and `rollback` commands need two packages with the same
signature identity, so they cannot cross this change. Never sign an old package
again to get around the check.

1. Drain and back up the old site with its own launcher. Dump the database with
   `pg_dump -Fc`. Stop the old site and keep it unchanged.
2. Install the new release into a new directory. Do not start it. Replace its
   `.env`, `.job-keys.env`, `config/` and `data/` with copies from the old site.
   Rename the settings as in step 5 above. Keep the new `.compose-project`.
3. Start only PostgreSQL and Valkey. Recreate the empty `babilus` database and
   load the dump with `pg_restore --no-owner --exit-on-error -U babilus`. Then
   migrate the schema, [rebuild the queue](../operations/runbook.md#full-priority-queue-rebuild)
   and start the site.
4. To roll back, stop the new site and start the old one with its own launcher.

## Roll back

Keep the old directory, bundle, images, keys and backups until the rollback window
closes. A single-role rollback to an image from before this change is not possible,
because that image has no `babilus-*` commands. Roll back the whole site.

1. Close ingress, enable maintenance, drain and stop all new services except
   PostgreSQL. Decide what happens to writes made since the switch.
2. Restore the database names or the data.
   - If the schema version has not changed, run the script from step 7 with the
     two names swapped: `rename-database.sh "$PG" babilus "$OLD"`. Rows written
     since the switch stay. The old release completes jobs that the new one
     accepted, but not jobs of a kind that only the new release knows.
   - If you applied migrations, the old images refuse the new schema. Restore the
     backup from step 3 on separate volumes, or start the preserved PostgreSQL 16
     files as the [runbook](../operations/runbook.md#from-postgresql-16-to-19)
     describes. Later writes are missing there.
3. Move `data/` back to the old directory. Restore the old units and tunnel
   configuration.
4. Start the old bundle from the old directory with the same project name and its
   own `.env` and key files. Receivers that accept both header pairs need no change.
5. Verify as in step 12 before you reopen ingress.

Stop if a key file, volume, row count or image cannot be matched. Never create new
keys, reset a volume or edit the migration ledger to continue.
