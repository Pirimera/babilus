#!/bin/sh
set -eu
# Only substitute the credential. Leave Nginx variables and Docker DNS intact.
case ${PLATFORM_ADMIN_KEY:-} in
    ''|*[!A-Za-z0-9_./+=~-]*)
        echo "ops-console: PLATFORM_ADMIN_KEY is missing or unsafe for Nginx" >&2
        exit 1 ;;
esac
umask 077
awk '{gsub(/\$\{PLATFORM_ADMIN_KEY\}/, ENVIRON["PLATFORM_ADMIN_KEY"]); print}' \
    /etc/nginx/default.conf.template > /run/brain/default.conf
unset PLATFORM_ADMIN_KEY
exec "$@"
