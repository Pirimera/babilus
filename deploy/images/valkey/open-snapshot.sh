#!/bin/sh
# Valkey refuses the snapshot format of Redis 7.4. Convert it once, before the server starts.
# Format 12 only adds hash field expiry, which Babilus never stores. Without it the
# contents equal format 11. The checker rejects anything else and the original stays.
set -eu

file=/data/dump.rdb
if [ "${1:-}" = valkey-server ] && [ -f "$file" ] && [ "$(head -c 9 "$file")" = REDIS0012 ]; then
    copy=/data/dump.rdb.converting
    size=$(stat -c %s "$file")
    rm -f "$copy"
    # Write a new file. In a sticky /data the kernel can refuse to reopen another user's file.
    # Eight zero bytes mark a snapshot without a checksum.
    (
        umask 077
        {
            printf REDIS0011
            tail -c +10 "$file" | head -c "$((size - 17))"
            head -c 8 /dev/zero
        } >"$copy"
    )
    test "$(stat -c %s "$copy")" = "$size"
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
