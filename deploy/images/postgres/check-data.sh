#!/bin/sh
# Refuse files from an older major version. Without this check the server would
# start with an empty database next to them.
set -eu

if [ ! -s "$PGDATA/PG_VERSION" ] && [ -s /var/lib/postgresql/data/PG_VERSION ]; then
    old="$(cat /var/lib/postgresql/data/PG_VERSION)"
    echo "This volume holds PostgreSQL $old data. Run tools/database/upgrade-postgres.sh before using version $PG_MAJOR." >&2
    exit 1
fi
exec docker-entrypoint.sh "$@"
