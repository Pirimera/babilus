#!/usr/bin/env bash
# Run only synthetic, local traffic. No provider credentials or production configuration.
# Without an argument every check runs here. CI runs the parts on separate machines:
#   verify.sh lint | build | suites PART RESULTS | coverage RESULTS
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD"
python_bin="${PILOT_PYTHON:-$root/tools/.venv/bin/python}"
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$root/target}"
export PYTHONUNBUFFERED=1

require_python() {
  if [[ ! -x "$python_bin" ]]; then
    echo "Use the tools development environment." >&2
    exit 1
  fi
}

require_stores() {
  require_python
  export PG_BIN="${PG_BIN:-$(pg_config --bindir)}"
  if [[ "$(id -u)" == 0 || ! -x "$PG_BIN/initdb" ]]; then
    echo "Use a non-root user and PostgreSQL tools." >&2
    exit 1
  fi
}

lint() {
  require_python
  "$python_bin" -m ruff check tests
  "$python_bin" -m ruff format --check tests
  cargo fmt --all --check
  cargo clippy --locked --workspace --all-targets -- -D warnings
  cargo test --locked --workspace
}

build() {
  cargo build --locked --release --workspace
}

suites() {
  require_stores
  "$python_bin" -m tests.shards run "$1" "$2"
}

coverage() {
  require_python
  "$python_bin" -m tests.shards verify "$1"
}

case "${1:-all} $#" in
  "all 0")
    require_stores
    results="$(mktemp -d)"
    trap 'rm -rf -- "$results"' EXIT
    lint
    build
    suites all "$results"
    coverage "$results"
    ;;
  "lint 1") lint ;;
  "build 1") build ;;
  "suites 3") suites "$2" "$3" ;;
  "coverage 2") coverage "$2" ;;
  *)
    echo "Usage: verify.sh [lint | build | suites PART RESULTS | coverage RESULTS]" >&2
    exit 2
    ;;
esac
