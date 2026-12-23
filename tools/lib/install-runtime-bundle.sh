#!/usr/bin/env bash
# Install the device runtime bundle under BABILUS_ROOT (scripts, training, compose).

babilus_install_runtime_bundle() {
  local target="${1:?BABILUS_ROOT required}"
  local repo_root="${2:?repo root required}"
  local manifest="${3:-${repo_root}/deploy/releases/runtime-bundle.txt}"

  if [[ ! -f "$manifest" ]]; then
    echo "ERROR: runtime bundle manifest not found: $manifest" >&2
    return 1
  fi

  echo "==> Installing runtime bundle → ${target}"

  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%%#*}"
    line="${line#"${line%%[![:space:]]*}"}"
    line="${line%"${line##*[![:space:]]}"}"
    [[ -z "$line" ]] && continue

    local src="${repo_root}/${line}"
    if [[ ! -e "$src" ]]; then
      echo "ERROR: bundle source missing: ${src}" >&2
      return 1
    fi

    if [[ "$line" == */ ]]; then
      local dest="${target}/${line}"
      mkdir -p "$(dirname "$dest")"
      mkdir -p "$dest"
      # Local virtual environments and caches contain host-specific absolute paths.
      tar -C "$src" --exclude=.venv --exclude=__pycache__ --exclude=.pytest_cache \
        --exclude=.mypy_cache --exclude=.ruff_cache -cf - . | tar -C "$dest" -xf -
      continue
    fi

    local dest="${target}/${line}"
    mkdir -p "$(dirname "$dest")"
    cp -a "$src" "$dest"
    if [[ "$dest" == *.sh ]]; then
      chmod +x "$dest"
    fi
  done < "$manifest"

  # Preserve installed Linux command paths for existing systemd units and cron.
  # Only entry points in this release receive aliases, never an entire source tree.
  if [[ -L "$target/scripts" ]]; then
    echo "Refusing an indirect compatibility directory: $target/scripts" >&2
    return 1
  fi
  mkdir -p "$target/scripts"
  while IFS= read -r line || [[ -n "$line" ]]; do
    case "$line" in
      tools/models/*|tools/release/*.sh|tools/diagnostics/*|deploy/install/*.py)
        ln -sfnT "../$line" "$target/scripts/${line##*/}"
        ;;
    esac
  done < "$manifest"

  # Compose resolves bind mounts from the first file, including symlinks.
  # Rebase the known relative references for scripts using the previous paths.
  local layer legacy rendered
  while IFS= read -r line || [[ -n "$line" ]]; do
    [[ "$line" == deploy/compose/*.yaml ]] || continue
    layer="$target/$line"
    legacy="${layer##*/}"
    legacy="docker-compose.${legacy%.yaml}.yml"
    if [[ "$legacy" == docker-compose.base.yml ]]; then
      legacy=docker-compose.yml
    fi
    rendered="$(mktemp "$target/deploy/compose-compat.XXXXXXXX")"
    sed -E 's|[.][.]/[.][.]/|../|g; s/file: (control|console)\.yaml/file: docker-compose.\1.yml/g' \
      "$layer" > "$rendered"
    mv -fT -- "$rendered" "$target/deploy/$legacy"
  done < "$manifest"

  # Executable helpers under tools/lib (if any).
  find "${target}/tools/lib" -maxdepth 1 -name '*.sh' -exec chmod +x {} + 2>/dev/null || true

  echo "    Runtime tools: ${target}/tools/"
  echo "    Training package: ${target}/apps/training/"
  echo "    Compose files: ${target}/deploy/"
}

babilus_verify_runtime_bundle_manifest() {
  local repo_root="${1:?repo root required}"
  local manifest="${2:-${repo_root}/deploy/releases/runtime-bundle.txt}"
  local missing=0

  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%%#*}"
    line="${line#"${line%%[![:space:]]*}"}"
    line="${line%"${line##*[![:space:]]}"}"
    [[ -z "$line" ]] && continue
    if [[ ! -e "${repo_root}/${line}" ]]; then
      echo "ERROR: runtime bundle manifest references missing path: ${line}" >&2
      missing=1
    fi
  done < "$manifest"

  return "$missing"
}

# Both bootstrap and deployment consume the release artifact produced from this checkout.
babilus_install_release() {
  local target="${1:?BABILUS_ROOT required}"
  local repo_root="${2:?repo root required}"
  local release_file="${3:?release.env required}"
  local commit
  if [[ -e "$target/current/portable.json" || -e "$target/portable.json" ]]; then
    echo "Use the portable upgrade command for this installation." >&2
    return 1
  fi
  commit="$(git -C "$repo_root" rev-parse --verify HEAD)"
  python3 "$repo_root/tools/lib/release.py" verify "$commit" "$release_file" --installed "$target/release.env" || return 1
  local training="${BABILUS_INSTALL_TRAINING:-false}"
  if [[ -x "$target/apps/training/.venv/bin/python" ]]; then
    training=true
  fi
  if [[ "$training" != true ]]; then
    python3 -I -c 'import yaml' || {
      echo "Install PyYAML for the system Python before installing the release." >&2
      return 1
    }
  fi
  babilus_verify_runtime_bundle_manifest "$repo_root"
  babilus_install_runtime_bundle "$target" "$repo_root"
  if [[ "$training" == true ]]; then
    python3 "$repo_root/tools/dev/sync-python.py" training --environment "$target/apps/training/.venv"
  fi
  mkdir -p "$target/releases"
  install -m 600 "$release_file" "$target/releases/$commit.env"
  install -m 600 "$release_file" "$target/release.env"
  printf '%s\n' "$commit" > "$target/.release-source"
}
