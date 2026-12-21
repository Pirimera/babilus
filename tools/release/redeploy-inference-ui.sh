#!/usr/bin/env bash
# Recreate gateway, vlm-service, and ops-console from local images.
# Requires deploy/.env or repo-root .env with PLATFORM_ADMIN_KEY and service URLs.
set -euo pipefail

ROOT="$(cd "$(dirname "$(realpath "$0")")/../.." && pwd)"
cd "$ROOT/deploy"

ENV_FILE="$ROOT/.env"
if [[ ! -f "$ENV_FILE" ]]; then
  echo "Missing $ENV_FILE — copy from .env.example and set PLATFORM_ADMIN_KEY" >&2
  exit 1
fi

export PLATFORM_ADMIN_KEY
PLATFORM_ADMIN_KEY="$(grep -E '^PLATFORM_ADMIN_KEY=' "$ENV_FILE" | cut -d= -f2-)"
export IMAGE_TAG="${IMAGE_TAG:-local}"

docker compose -f docker-compose.yml -f docker-compose.inference.yml --profile inference \
  build gateway vlm-service ops-console job-consumer

docker compose -f docker-compose.yml -f docker-compose.inference.yml --profile inference \
  up -d --force-recreate --no-deps gateway vlm-service ops-console job-consumer

echo "Redeployed gateway, vlm-service, ops-console, job-consumer"
