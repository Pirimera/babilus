#!/usr/bin/env bash
# Rebuild a development checkout. Released sites use the pinned deployment plan.
set -euo pipefail

ROOT="$(cd "$(dirname "$(realpath "$0")")/../.." && pwd)"
cd "$ROOT"
if [[ ! -s .env || ! -s .console-keys.env ]]; then
  echo "Configure the checkout and Console accounts first. See docs/operations/runbook.md." >&2
  exit 1
fi

stack=(docker compose --env-file .env -f deploy/compose/base.yaml -f deploy/compose/inference.yaml --profile inference --profile web-console)
services=(gateway vlm-service console job-consumer)
"${stack[@]}" build "${services[@]}"
"${stack[@]}" up -d --force-recreate --no-deps "${services[@]}"
echo "Redeployed gateway, vlm-service, console and job-consumer"
