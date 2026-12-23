# 0004 · Store durable records in PostgreSQL 19

**Status**. Implemented in source. An installation changes with its next store upgrade.

## Context

PostgreSQL 16 is supported until November 2028. Version 19 was released in November 2026 and is supported until November 2031. A server cannot open the files of another major version, and version 19 cannot be undone by starting an older image on the same files.

## Decision

Build the `postgres` role from PostgreSQL 19. Keep the service, volume and image names and the mount at `/var/lib/postgresql/data`. Each major version from 19 on stores its files in its own directory on that volume, such as `19/docker`.

Copy existing data with [`upgrade-postgres.sh`](../../tools/database/upgrade-postgres.sh). It dumps and restores instead of converting files with `pg_upgrade`, so the old files stay as they were and the new ones get data checksums. It compares a hash of every row before it accepts the copy.

## Consequences

The new image refuses to start on a volume that only holds older files. The upgrade needs downtime and free space for a second copy. The previous release opens its original files again after a rollback, without the writes made since. Follow the [upgrade procedure](../operations/runbook.md#from-postgresql-16-to-19). New stored values use LZ4 compression and just-in-time compilation is off, which are the defaults of version 19.
