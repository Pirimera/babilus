# Valkey serves the Redis protocol. The role, service name and REDIS_* settings stay.
# Stay on 8.1: Redis 7.4 can open its snapshots, so a release can still be rolled back.
FROM valkey/valkey:8.1-alpine@sha256:082126f460d612af52b7266ca1b20e870a2f03487c680fabd1d6c053f6d2d6b1

COPY --chmod=0555 open-snapshot.sh /usr/local/bin/
# Health checks and release tools use the redis-cli name on both servers.
RUN apk --no-cache upgrade \
    && redis-cli --version \
    && test -x /usr/local/bin/docker-entrypoint.sh \
    && test "$(id -u valkey):$(id -g valkey)" = 999:1000
# Upstream declares no volume. Compose needs it to keep the data on recreation.
VOLUME /data
ENTRYPOINT ["tini", "--", "open-snapshot.sh"]
CMD ["valkey-server"]
