FROM oven/bun:1.5.0@sha256:01967713f1169462f5d7a800801b3371a1061262bb44b9425a9049cee5d8eed8 AS build
WORKDIR /build
COPY package.json bun.lock bunfig.toml ./
COPY packages/publikit packages/publikit
COPY apps/console apps/console
COPY brand brand
# The synthetic examples on the Evaluate page
COPY capabilities/publishing/proofread/eval/cases.jsonl capabilities/publishing/proofread/eval/cases.jsonl
RUN bun install --frozen-lockfile && bun run build

FROM ubuntu:24.04@sha256:b70dd3c4c01054b2d52f59986b17a9b070612a0a8eee1bc8a8dde885bd120e18

RUN apt-get update --error-on=any \
    && DEBIAN_FRONTEND=noninteractive apt-get -y --no-install-recommends upgrade \
    && DEBIAN_FRONTEND=noninteractive apt-get -y --no-install-recommends install nginx \
    && rm -rf /var/lib/apt/lists/*

COPY LICENSE NOTICE /usr/share/doc/babilus/
COPY apps/console/nginx.conf /etc/nginx/nginx.conf
COPY --from=build /build/apps/console/dist /usr/share/nginx/console

USER www-data
RUN --network=none nginx -t && test -s /usr/share/nginx/console/licenses.md
EXPOSE 3091
CMD ["nginx", "-g", "daemon off;"]
