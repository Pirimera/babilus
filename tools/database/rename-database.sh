#!/usr/bin/env bash
# Rename a PostgreSQL role and the database of the same name in one transaction.
# Roles that extend the name, such as NAME_runtime, follow. Swap the names to go back.
set -euo pipefail

if [[ $# != 3 ]]; then
    echo "Usage: bash tools/database/rename-database.sh CONTAINER OLD_NAME NEW_NAME" >&2
    exit 2
fi
container="$1"
old="$2"
new="$3"
admin=rename_admin

fail() {
    echo "$1" >&2
    exit 1
}
for name in "$old" "$new"; do
    [[ "$name" =~ ^[a-z][a-z0-9_]*$ && "$name" != "$admin" ]] || fail "Invalid name: $name"
done
[[ "$old" != "$new" && "$old" != "${new}_"* && "$new" != "${old}_"* ]] || fail 'One name must not extend the other.'
sql() {
    docker exec -i --user postgres "$container" psql -X -qAt -v ON_ERROR_STOP=1 \
        -v old="$old" -v new="$new" -v admin="$admin" -h /var/run/postgresql -d postgres -U "$1"
}
sql "$old" <<< 'SELECT 1' > /dev/null || fail "Cannot connect as $old. Nothing changed."
# Roles that already use the new name would be mixed up with the renamed ones on the way back.
taken="$(sql "$old" <<< "SELECT rolname FROM pg_roles WHERE rolname <> :'admin'
    AND (rolname = :'new' OR starts_with(rolname, :'new' || '_'))")"
[[ -z "$taken" ]] || fail "These roles already use the name $new. Nothing changed:
$taken"
# Print no query text or address. Either could hold private data.
# Autovacuum workers are no clients. RENAME ends them itself and lets no new one start.
for ((i=0; i<5; i++)); do
    clients="$(sql "$old" <<< "SELECT pid, usename, application_name FROM pg_stat_activity
        WHERE datname = :'old' AND backend_type <> 'autovacuum worker'")"
    [[ -n "$clients" ]] || break
    # The container health check connects for a moment. A service stays connected.
    sleep 1
done
[[ -z "$clients" ]] || fail "Stop the clients of $old first (pid|role|application):
$clients"

# A role cannot rename itself. An interrupted run leaves only this extra role.
cleanup() {
    status=$?
    sql "$new" <<< 'DROP ROLE IF EXISTS :"admin"' 2> /dev/null \
        || sql "$old" <<< 'DROP ROLE IF EXISTS :"admin"' 2> /dev/null \
        || echo "Remove the role $admin" >&2
    exit "$status"
}
trap cleanup EXIT
sql "$old" <<< 'SET client_min_messages = warning; DROP ROLE IF EXISTS :"admin"; CREATE ROLE :"admin" SUPERUSER LOGIN;'
sql "$admin" << 'SQL'
BEGIN;
ALTER DATABASE :"old" RENAME TO :"new";
ALTER ROLE :"old" RENAME TO :"new";
SELECT format('ALTER ROLE %I RENAME TO %I', rolname, :'new' || substr(rolname, length(:'old') + 1))
  FROM pg_roles WHERE starts_with(rolname, :'old' || '_') AND rolname <> :'admin' \gexec
COMMIT;
SELECT 'Database ' || datname FROM pg_database WHERE datname = :'new';
SELECT 'Role ' || rolname FROM pg_roles WHERE rolname = :'new' OR starts_with(rolname, :'new' || '_') ORDER BY 1;
SQL
