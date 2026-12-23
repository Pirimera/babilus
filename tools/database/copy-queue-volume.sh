#!/usr/bin/env bash
# Copy the queue data of a former "redis" service into the named volume of "valkey".
set -euo pipefail

if (($# != 3)); then
    echo "Usage: bash tools/database/copy-queue-volume.sh OLD_CONTAINER PROJECT VALKEY_IMAGE" >&2
    exit 2
fi
old=$1 project=$2 image=$3
target="${project}_valkey_data"
[[ $project =~ ^[a-z0-9][a-z0-9_-]*$ ]] || { echo 'Invalid Compose project name' >&2; exit 2; }

source="$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}' "$old")"
[[ -n $source ]] || { echo 'The old container has no volume at /data' >&2; exit 1; }
if docker volume inspect "$target" >/dev/null 2>&1; then
    echo "$target already exists. Nothing was copied" >&2
    exit 1
fi
if [[ "$(docker inspect --format '{{.State.Running}}' "$old")" == true ]]; then
    test "$(docker exec "$old" redis-cli --raw SAVE)" = OK
    docker stop "$old" >/dev/null
fi
docker volume create --label "com.docker.compose.project=$project" \
    --label com.docker.compose.volume=valkey_data "$target" >/dev/null
# The old volume is mounted read-only and stays as the rollback copy.
if ! docker run --rm --network none --user 0 --entrypoint sh \
    -v "$source:/from:ro" -v "$target:/to" "$image" -ec '
        if [ -f /from/dump.rdb ]; then
            cp -p /from/dump.rdb /to/dump.rdb
            cmp /from/dump.rdb /to/dump.rdb
        fi
        chown -R valkey:valkey /to'; then
    docker volume rm "$target" >/dev/null
    echo 'The copy failed. The old volume is unchanged' >&2
    exit 1
fi
echo "Copied $source to $target"