# Keep the upstream server, user IDs and initialization scripts.
FROM postgres:19-alpine@sha256:6b82e2d3451fb17269ec8993e3aaad8e02f8d729c8c207a0a3cb83a3e938b6b8

# Replace the upstream gosu binary with Alpine's helper. Fail if a new base changes
# the privilege drop.
RUN apk --no-cache upgrade \
    && apk add --no-cache su-exec \
    && test -x /sbin/su-exec \
    && test ! -e /usr/local/bin/su-exec \
    && grep -q 'exec gosu postgres ' /usr/local/bin/docker-entrypoint.sh \
    && sed -i 's|exec gosu postgres |exec /sbin/su-exec postgres |' /usr/local/bin/docker-entrypoint.sh \
    && rm /usr/local/bin/gosu \
    && ! grep -w gosu /usr/local/bin/docker-entrypoint.sh \
    && test "$PG_MAJOR" = 19

# The volume stays mounted at /var/lib/postgresql/data. Each major version has its
# own directory there, so the previous release can still open its files.
ENV PGDATA=/var/lib/postgresql/data/19/docker
COPY --chmod=0555 check-data.sh /usr/local/bin/
ENTRYPOINT ["check-data.sh"]
CMD ["postgres"]
