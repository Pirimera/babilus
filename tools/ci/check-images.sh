#!/usr/bin/env bash
# Exercise native service images without publishing ports or sharing any live configuration.
set -euo pipefail

if [[ $# != 2 ]]; then
    echo "Usage: bash tools/ci/check-images.sh GATEWAY_IMAGE CONSUMER_IMAGE" >&2
    exit 2
fi
cd "$(dirname "$0")/../.."
gateway_image="$1"
consumer_image="$2"
case "$(uname -m)" in
    x86_64) arch=amd64 ;;
    aarch64|arm64) arch=arm64 ;;
    *) echo 'Unsupported native architecture' >&2; exit 1 ;;
esac
for image in "$gateway_image" "$consumer_image"; do
    test "$(docker image inspect --format '{{.Architecture}}' "$image")" = "$arch"
    test "$(docker image inspect --format '{{.Config.User}}' "$image")" = '1000:1000'
done

umask 077
tmp="$(mktemp -d)"
network=""
volume=""
stores=()
services=()
cleanup() {
    if (( ${#services[@]} )); then
        docker container stop --time 10 "${services[@]}" >/dev/null || true
        docker container rm --volumes "${services[@]}" >/dev/null || true
    fi
    if (( ${#stores[@]} )); then
        docker container stop --time 5 "${stores[@]}" >/dev/null || true
        docker container rm --volumes "${stores[@]}" >/dev/null || true
    fi
    if [[ -n "$volume" ]]; then
        docker volume rm "$volume" >/dev/null || true
    fi
    if [[ -n "$network" ]]; then
        docker network rm "$network" >/dev/null || true
    fi
    rm -rf -- "$tmp"
}
trap cleanup EXIT
trap 'exit 130' INT TERM
fixtures="$tmp/fixtures"
bash tools/ci/stage-image-fixtures.sh "$fixtures"
network="$(docker network create --internal "babilus-check-$(openssl rand -hex 8)")"
password="$(openssl rand -hex 24)"
printf 'POSTGRES_USER=runner\nPOSTGRES_DB=runner\nPOSTGRES_PASSWORD=%s\n' "$password" > "$tmp/db.env"
{
    printf 'DATABASE_URL=postgresql://runner:%s@postgres:5432/runner\n' "$password"
    printf 'PLATFORM_ADMIN_KEY=%s\n' "$(openssl rand -hex 32)"
    printf 'JOB_SECRET_KEYS={"v1":"%s"}\n' "$(openssl rand -base64 32)"
    printf '%s\n' 'VALKEY_URL=redis://valkey:6379/0' 'DEVICE_PROFILE=dev-local' \
        'REQUIRE_SECURE_CONFIG=true' 'LLM_MOCK=false' 'VLM_MOCK=false'
} > "$tmp/runtime.env"

wait_healthy() {
    local container="$1" role="$2" state i
    for ((i=0; i<60; i++)); do
        state="$(docker inspect --format '{{if .State.Running}}{{.State.Health.Status}}{{else}}stopped{{end}}' "$container")" || break
        if [[ "$state" == healthy ]]; then
            return 0
        fi
        [[ "$state" != stopped ]] || break
        sleep 1
    done
    echo "$role did not become healthy" >&2
    docker logs --tail 12 "$container" >&2 || true
    exit 1
}

# Build the release recipes into disposable test images without pulling local tags.
docker compose -f tools/ci/stores/compose.yml build --no-cache
run=(docker run --detach --network "$network" --health-interval 1s --health-timeout 4s)
db="$("${run[@]}" --network-alias postgres --env-file "$tmp/db.env" \
    --mount "type=bind,src=$fixtures/init.sql,dst=/docker-entrypoint-initdb.d/init.sql,readonly" \
    --health-cmd 'pg_isready -h 127.0.0.1 -U runner -d runner' \
    --pull never babilus-ci-postgres:test)"
stores+=("$db")
# Upgrade a synthetic PostgreSQL 16 volume, as an existing site does.
postgres16=postgres:16-alpine@sha256:e7642ac3e515e24afb33f63eb6a21f3326e4c0ae6110129f5ef206ee48502c93
docker pull --quiet "$postgres16" >/dev/null
volume="$(docker volume create)"
older="$("${run[@]}" --env-file "$tmp/db.env" --mount "type=volume,src=$volume,dst=/var/lib/postgresql/data" \
    --mount "type=bind,src=$fixtures/init.sql,dst=/docker-entrypoint-initdb.d/init.sql,readonly" \
    --health-cmd 'pg_isready -h 127.0.0.1 -U runner -d runner' "$postgres16")"
stores+=("$older")
wait_healthy "$older" 'postgres 16'
docker exec "$older" psql -qU runner -c "INSERT INTO jobs(id,tenant_id,job_type,payload_json)
    SELECT 'job_'||n, 'synthetic', 'recognize', '{\"name\":\"örnek\"}' FROM generate_series(1,500) n"
newer=("${run[@]}" --env-file "$tmp/db.env" --mount "type=volume,src=$volume,dst=/var/lib/postgresql/data" \
    --health-cmd 'pg_isready -h 127.0.0.1 -U runner -d runner' --pull never babilus-ci-postgres:test)
# An unprepared volume must stop the new server instead of starting an empty database.
refused="$("${newer[@]}")"
stores+=("$refused")
test "$(docker wait "$refused")" = 1
bash tools/database/upgrade-postgres.sh "$older" babilus-ci-postgres:test
docker stop "$older" >/dev/null
upgraded="$("${newer[@]}")"
stores+=("$upgraded")
wait_healthy "$upgraded" 'upgraded postgres'
test "$(docker exec "$upgraded" psql -XqAtU runner -c 'SELECT count(*) FROM jobs')" = 500
# A site from before the namespace change renames its database and login roles.
rename=(bash tools/database/rename-database.sh "$upgraded")
docker exec "$upgraded" psql -XqU runner -c "CREATE ROLE runner_app LOGIN PASSWORD '$password'" \
    -c 'GRANT SELECT ON jobs TO runner_app'
docker exec --detach "$upgraded" psql -XqU runner -c 'SELECT pg_sleep(300)'
for ((i=0; i<20; i++)); do
    open="$(docker exec "$upgraded" psql -XqAtU runner -d postgres -c \
        "SELECT count(*) FROM pg_stat_activity WHERE datname = 'runner'")"
    [[ "$open" == 0 ]] || break
    sleep 0.5
done
if "${rename[@]}" runner renamed 2>/dev/null; then
    echo 'A database in use was renamed' >&2
    exit 1
fi
docker exec "$upgraded" psql -XqU runner -d postgres -o /dev/null -c \
    "SELECT pg_terminate_backend(pid, 5000) FROM pg_stat_activity WHERE datname = 'runner'"
# A slow autovacuum must not block the rename in either direction.
docker exec "$upgraded" psql -XqU runner -c 'ALTER SYSTEM SET autovacuum_naptime = 1' \
    -c 'SELECT pg_reload_conf()' -o /dev/null \
    -c 'CREATE TABLE churn WITH (autovacuum_vacuum_cost_delay = 100, autovacuum_vacuum_cost_limit = 1)
        AS SELECT generate_series(1, 100000) n' -c 'DELETE FROM churn'
wait_autovacuum() {
    local i
    for ((i=0; i<60; i++)); do
        [[ "$(docker exec "$1" psql -XqAtU "$2" -d postgres -c "SELECT count(*) FROM pg_stat_activity
            WHERE datname = '$2' AND backend_type = 'autovacuum worker' AND query LIKE '%churn%'")" == 0 ]] || return 0
        sleep 0.5
    done
    echo 'No autovacuum worker started' >&2
    exit 1
}
wait_autovacuum "$upgraded" runner
"${rename[@]}" runner renamed
docker stop "$upgraded" >/dev/null
# The new release recreates the container with the new names on the same volume.
sed 's/=runner$/=renamed/' "$tmp/db.env" > "$tmp/renamed.env"
renamed="$("${run[@]}" --env-file "$tmp/renamed.env" --mount "type=volume,src=$volume,dst=/var/lib/postgresql/data" \
    --health-cmd 'pg_isready -h 127.0.0.1 -U renamed -d renamed' --pull never babilus-ci-postgres:test)"
stores+=("$renamed")
wait_healthy "$renamed" 'renamed postgres'
address="$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$renamed")"
for role in renamed renamed_app; do
    # The container address requires the password, unlike loopback.
    test "$(docker exec --env PGPASSWORD="$password" "$renamed" \
        psql -XqAt -h "$address" -U "$role" -d renamed -c 'SELECT count(*) FROM jobs')" = 500
done
wait_autovacuum "$renamed" renamed
bash tools/database/rename-database.sh "$renamed" renamed runner
test "$(docker exec "$renamed" psql -XqAtU runner -c 'SELECT count(*) FROM jobs')" = 500
docker stop "$renamed" >/dev/null
docker start "$older" >/dev/null
wait_healthy "$older" 'postgres 16 after rollback'

# Start on synthetic data written by Redis 7.4, as an upgraded site does.
cache="$(docker create --network "$network" --health-interval 1s --health-timeout 4s \
    --network-alias valkey --health-cmd 'valkey-cli ping' --pull never babilus-ci-valkey:test)"
stores+=("$cache")
base64 -d tools/ci/stores/redis-7.4.rdb.b64 > "$tmp/dump.rdb"
docker cp "$tmp/dump.rdb" "$cache:/data/dump.rdb"
docker start "$cache" >/dev/null
wait_healthy "$db" postgres
wait_healthy "$cache" valkey
test "$(docker inspect --format '{{range .Mounts}}{{.Destination}}{{end}}' "$cache")" = /data
test "$(docker exec "$cache" valkey-cli --raw GET platform:maintenance_mode)" = true
test "$(docker exec "$cache" valkey-cli --raw ZRANGE queue:jobs:v2:normal 0 -1 | xargs)" = 'job_a job_b'
docker exec "$cache" cat /data/dump.rdb.redis-7.4 | cmp - "$tmp/dump.rdb"
# A site from before the rename keeps its queue when the data moves to the named volume.
project="queue-copy-$(openssl rand -hex 4)"
bash tools/database/copy-queue-volume.sh "$cache" "$project" babilus-ci-valkey:test
moved="$(docker run --detach --network none --mount "type=volume,src=${project}_valkey_data,dst=/data" \
    --health-interval 1s --health-cmd 'valkey-cli ping' --pull never babilus-ci-valkey:test)"
stores+=("$moved")
wait_healthy "$moved" 'moved valkey'
test "$(docker exec "$moved" valkey-cli --raw ZRANGE queue:jobs:v2:normal 0 -1 | xargs)" = 'job_a job_b'
if bash tools/database/copy-queue-volume.sh "$cache" "$project" babilus-ci-valkey:test 2>/dev/null; then
    echo 'An existing volume was overwritten' >&2
    exit 1
fi
docker rm --force "$moved" >/dev/null
docker volume rm "${project}_valkey_data" >/dev/null
docker start "$cache" >/dev/null
wait_healthy "$cache" valkey
docker exec "$cache" valkey-cli FLUSHALL >/dev/null

runtime=("${run[@]}" --env-file "$tmp/runtime.env" --cap-drop ALL \
    --security-opt no-new-privileges --read-only \
    --mount "type=bind,src=$fixtures/config,dst=/app/config,readonly")
gateway="$("${runtime[@]}" --network-alias gateway "$gateway_image")"
services+=("$gateway")
consumer="$("${runtime[@]}" --network-alias job-consumer "$consumer_image")"
services+=("$consumer")
probe=/usr/local/bin/babilus-health
wait_healthy "$gateway" gateway
wait_healthy "$consumer" consumer
docker exec "$gateway" "$probe" gateway --ready
docker exec "$consumer" "$probe" consumer --ready
docker exec "$gateway" /usr/local/bin/babilus-gateway --check
docker exec "$consumer" /usr/local/bin/babilus-consumer --check

# The gateway stays alive during maintenance but cannot receive work.
docker exec "$cache" valkey-cli SET platform:maintenance_mode true >/dev/null
if docker exec "$gateway" "$probe" gateway --ready; then
    echo 'Maintenance did not disable readiness' >&2
    exit 1
fi
docker exec "$gateway" "$probe" gateway
docker exec "$cache" valkey-cli SET platform:maintenance_mode false >/dev/null
docker exec "$gateway" "$probe" gateway --ready
printf 'Native %s gateway and consumer passed liveness, readiness and maintenance checks\n' "$arch"
