#!/bin/sh
# Valkey refuses the snapshot format of Redis 7.4. Convert it once, before the server starts.
# Format 12 only adds hash field expiry, which Babilus never stores. Without it the
# contents equal format 11. The checker rejects anything else and the original stays.
set -eu

file=/data/dump.rdb
if [ "${1:-}" = valkey-server ] && [ -f "$file" ] && [ "$(head -c 9 "$file")" = REDIS0012 ]; then
    copy=/data/dump.rdb.converting
    cp -p "$file" "$copy"
    printf REDIS0011 | dd of="$copy" conv=notrunc status=none
    # Eight zero bytes mark a snapshot without a checksum.
    dd if=/dev/zero of="$copy" bs=1 count=8 seek="$(($(stat -c %s "$copy") - 8))" conv=notrunc status=none
    if ! valkey-check-rdb "$copy" >/dev/null; then
        rm -f "$copy"
        echo 'Cannot convert the Redis 7.4 snapshot. The original is unchanged.' >&2
        exit 1
    fi
    ln -f "$file" /data/dump.rdb.redis-7.4
    sync "$copy"
    mv "$copy" "$file"
    echo 'Converted the Redis 7.4 snapshot. The original is dump.rdb.redis-7.4.' >&2
fi
exec docker-entrypoint.sh "$@"
