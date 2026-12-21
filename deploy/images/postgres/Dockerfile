# Keep the upstream server, data directory, user IDs and initialization scripts.
FROM postgres:16-alpine@sha256:e7642ac3e515e24afb33f63eb6a21f3326e4c0ae6110129f5ef206ee48502c93

# The upstream su-exec alias points to gosu. Replace both with Alpine's helper.
# Fail if a new base changes the privilege drop or the alias.
RUN apk --no-cache upgrade \
    && apk add --no-cache su-exec \
    && test -x /sbin/su-exec \
    && test "$(readlink /usr/local/bin/su-exec)" = gosu \
    && grep -q 'exec gosu postgres ' /usr/local/bin/docker-entrypoint.sh \
    && sed -i 's|exec gosu postgres |exec /sbin/su-exec postgres |' /usr/local/bin/docker-entrypoint.sh \
    && rm /usr/local/bin/su-exec /usr/local/bin/gosu \
    && ! grep -w gosu /usr/local/bin/docker-entrypoint.sh
