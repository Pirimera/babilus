#!/bin/sh
set -eu
# Substitute only the placeholders below. Leave Nginx variables and Docker DNS intact.
case ${PLATFORM_ADMIN_KEY:-} in
    ''|*[!A-Za-z0-9_./+=~-]*)
        echo "ops-console: PLATFORM_ADMIN_KEY is missing or unsafe for Nginx" >&2
        exit 1 ;;
esac
# Clients can forge identity headers. Forward them only behind a trusted proxy.
# Accept the same values as the gateway.
case $(printf %s "${OPS_REQUIRE_TAILSCALE:-false}" | tr '[:upper:]' '[:lower:]') in
    true|1|yes|on) prefix='$http_' ;;
    false|0|no|off) prefix='' ;;
    *)
        echo "ops-console: OPS_REQUIRE_TAILSCALE must be true or false" >&2
        exit 1 ;;
esac
umask 077
awk -v prefix="$prefix" '{
    gsub(/\$\{PLATFORM_ADMIN_KEY\}/, ENVIRON["PLATFORM_ADMIN_KEY"])
    gsub(/\$\{X_TAILSCALE_USER_LOGIN\}/, prefix ? prefix "x_tailscale_user_login" : "")
    gsub(/\$\{TAILSCALE_USER_LOGIN\}/, prefix ? prefix "tailscale_user_login" : "")
    gsub(/\$\{TAILSCALE_USER_NAME\}/, prefix ? prefix "tailscale_user_name" : "")
    print
}' \
    /etc/nginx/default.conf.template > /run/babilus/default.conf
unset PLATFORM_ADMIN_KEY
exec "$@"
