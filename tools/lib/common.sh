#!/usr/bin/env bash
# Shared helpers for brain shell scripts.

# Resolve repository root from a script path (typically "${BASH_SOURCE[0]}").
brain_repo_root() {
  local script_path="${1:?script path required}"
  cd "$(dirname "$(realpath "$script_path")")/../.." && pwd
}

# Print env file path (ENV_FILE override or repo-root .env).
brain_env_file() {
  local repo_root="${1:?repo root required}"
  printf '%s\n' "${ENV_FILE:-${repo_root}/.env}"
}

# Source repo .env when the file exists (respects existing exported vars).
brain_load_env_file() {
  local repo_root="${1:?repo root required}"
  local env_file
  env_file="$(brain_env_file "$repo_root")"
  if [[ ! -f "$env_file" ]]; then
    return 0
  fi
  set -a
  # shellcheck disable=SC1090
  source "$env_file"
  set +a
}
