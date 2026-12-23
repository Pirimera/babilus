#!/usr/bin/env bash
# Copy a running PostgreSQL server into a newer major version on the same volume.
# The old files are only read. Stop every writer first and keep a tested backup.
set -euo pipefail

if [[ $# != 2 ]]; then
    echo "Usage: bash tools/database/upgrade-postgres.sh OLD_CONTAINER NEW_IMAGE" >&2
    exit 2
fi
old="$1"
image="$2"
data=/var/lib/postgresql/data

fail() {
    echo "$1" >&2
    exit 1
}
volume="$(docker inspect --format \
    "{{range .Mounts}}{{if eq .Destination \"$data\"}}{{.Name}}{{end}}{{end}}" "$old")"
[[ -n "$volume" ]] || fail "The old container has no named volume at $data"
user="$(docker exec "$old" printenv POSTGRES_USER)"
db="$(docker exec "$old" printenv POSTGRES_DB)"
before() { docker exec -i "$old" psql -X -qAt -v ON_ERROR_STOP=1 -U "$user" -d "$db" "$@" < /dev/null; }
from=$(( $(before -c 'SHOW server_version_num') / 10000 ))
to="$(docker image inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$image" | sed -n 's/^PG_MAJOR=//p')"
[[ "$to" =~ ^[0-9]+$ ]] && (( to > from )) || fail "Expected an image newer than PostgreSQL $from"
[[ "$(before -c "SELECT count(*) FROM pg_database WHERE NOT datistemplate AND datname NOT IN ('postgres', current_database())")" == 0 ]] \
    || fail "The server holds other databases"

target="$data/$to"
helper() {
    docker run --rm --pull never --network none --mount "type=volume,src=$volume,dst=$data" \
        --entrypoint sh "$image" -euc "$1"
}
helper "test ! -e $target/docker" || fail "The volume already holds PostgreSQL $to data"
# An interrupted run leaves only these two directories.
helper "rm -rf $target/restoring $target/dump; install -d -o postgres -g postgres -m 700 $target $target/dump"

new=""
password="$(mktemp)"
cleanup() {
    status=$?
    if [[ -n "$new" ]]; then
        docker rm --force --volumes "$new" > /dev/null || true
    fi
    rm -f -- "$password"
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

# The random password lasts until the original roles are restored. The shared network
# namespace reaches the old server on loopback. The new server opens no port.
printf 'POSTGRES_USER=%s\nPOSTGRES_DB=postgres\nPOSTGRES_PASSWORD=%s\n' \
    "$user" "$(openssl rand -hex 24)" > "$password"
new="$(docker run --detach --pull never --network "container:$old" --shm-size 2g \
    --env-file "$password" --env "PGDATA=$target/restoring" \
    --mount "type=volume,src=$volume,dst=$data" --entrypoint docker-entrypoint.sh "$image" \
    postgres -c listen_addresses= -c max_wal_size=8GB -c maintenance_work_mem=512MB)"
for ((i = 0; i < 120; i++)); do
    # The entrypoint stays process 1 until initialization has finished.
    if docker exec "$new" sh -c 'test "$(cat /proc/1/comm)" = postgres && pg_isready -q'; then
        break
    fi
    [[ "$(docker inspect --format '{{.State.Running}}' "$new")" == true ]] || {
        docker logs --tail 15 "$new" >&2
        fail "The new server stopped"
    }
    sleep 1
done
after() { docker exec -i "$new" psql -X -qAt -v ON_ERROR_STOP=1 -U "$user" "$@"; }
after -d postgres -c 'SELECT 1' < /dev/null > /dev/null

echo "Copying PostgreSQL $from to $to"
workers=$(( $(nproc) / 2 ))
workers=$(( workers < 1 ? 1 : workers > 8 ? 8 : workers ))
source=(-h 127.0.0.1 -p 5432 -U "$user" -w)
# The first role exists already. Its password and attributes are still restored.
docker exec "$new" pg_dumpall "${source[@]}" --globals-only \
    | grep -vxE "CREATE ROLE \"?$user\"?;" | after -d postgres > /dev/null
docker exec --user postgres "$new" pg_dump "${source[@]}" -d "$db" --create -Fd -Z lz4 -j "$workers" -f "$target/dump/db"
docker exec --user postgres "$new" pg_restore -U "$user" -d postgres --create --exit-on-error -j "$workers" "$target/dump/db"
docker exec "$new" vacuumdb -U "$user" --all --analyze-only -j "$workers" --quiet

echo "Comparing every row"
# A row written to the old server after the copy also shows up as a difference.
compare="SELECT format('SELECT %L, count(*), coalesce(sum(hashtextextended(t::text, 0)::numeric), 0) FROM %I.%I t',
    schemaname || '.' || tablename, schemaname, tablename)
  FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema') ORDER BY 1 \\gexec
SELECT schemaname, sequencename, last_value FROM pg_sequences ORDER BY 1, 2;
SELECT datname, encoding, datcollate, datctype FROM pg_database WHERE datname = current_database();
SELECT rolname, rolsuper, rolcanlogin, rolpassword FROM pg_authid WHERE rolname !~ '^pg_' ORDER BY 1;"
settings="SET TimeZone = 'UTC'; SET extra_float_digits = 1;"
docker exec -i "$old" psql -X -qAt -v ON_ERROR_STOP=1 -U "$user" -d "$db" <<< "$settings $compare" | sha256sum > "$password" &
reader=$!
restored="$(after -d "$db" <<< "$settings $compare" | sha256sum)"
wait "$reader" || fail "Cannot read the old server"
[[ "$restored" == "$(cat "$password")" ]] || fail "The copy differs from the old server. The old files are unchanged."
[[ "$(after -d "$db" -c 'SELECT count(*) FROM pg_index WHERE NOT indisvalid' < /dev/null)" == 0 ]] || fail "The copy has invalid indexes"

docker stop --time 120 "$new" > /dev/null
[[ "$(docker inspect --format '{{.State.ExitCode}}' "$new")" == 0 ]] || fail "The new server did not stop cleanly"
helper "rm -rf $target/dump; mv $target/restoring $target/docker; sync"
echo "PostgreSQL $to is ready on $volume. The PostgreSQL $from files are unchanged."
