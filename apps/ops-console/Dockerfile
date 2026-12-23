FROM ubuntu:24.04@sha256:b70dd3c4c01054b2d52f59986b17a9b070612a0a8eee1bc8a8dde885bd120e18

RUN apt-get update --error-on=any \
    && DEBIAN_FRONTEND=noninteractive apt-get -y --no-install-recommends upgrade \
    && DEBIAN_FRONTEND=noninteractive apt-get -y --no-install-recommends install nginx mawk \
    && rm -rf /var/lib/apt/lists/* \
    && install -d -m 0700 -o www-data -g www-data /run/babilus

COPY LICENSE NOTICE /usr/share/doc/babilus/
COPY apps/ops-console/nginx.conf apps/ops-console/default.conf.template /etc/nginx/
COPY --chmod=0555 apps/ops-console/entrypoint.sh /entrypoint.sh
COPY apps/ops-console/src/index.html /usr/share/nginx/html/index.html

USER www-data
RUN --network=none ! /entrypoint.sh true \
    && PLATFORM_ADMIN_KEY=build-check /entrypoint.sh nginx -t \
    && grep -Fq 'Bearer build-check' /run/babilus/default.conf \
    && grep -Fq 'proxy_pass http://$gateway_upstream' /run/babilus/default.conf \
    && ! grep -Fq 'http_tailscale' /run/babilus/default.conf \
    && ! PLATFORM_ADMIN_KEY=build-check OPS_REQUIRE_TAILSCALE=maybe /entrypoint.sh true \
    && PLATFORM_ADMIN_KEY=build-check OPS_REQUIRE_TAILSCALE=true /entrypoint.sh nginx -t \
    && grep -Fq 'Tailscale-User-Login "$http_tailscale_user_login"' /run/babilus/default.conf \
    && rm /run/babilus/default.conf
EXPOSE 3090
ENTRYPOINT ["/entrypoint.sh"]
CMD ["nginx", "-g", "daemon off;"]
