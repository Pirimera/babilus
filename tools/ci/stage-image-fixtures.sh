#!/usr/bin/env bash
# Only public catalogs and the initial schema belong in the disposable mounts.
set -euo pipefail

tmp="$(realpath "${1:?Provide a new directory inside a temporary directory}")"
mkdir "$tmp"
cd "$(dirname "$0")/../.."
cp --parents config/devices/profiles.yaml config/providers/registry.yaml \
    config/models/*.yaml config/prompts/catalog.yaml config/voices/default.yaml \
    config/schemas/*.json "$tmp/"
cp database/schema/init.sql "$tmp/init.sql"
chmod -R a+rX "$tmp/config" "$tmp/init.sql"
