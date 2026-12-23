#!/usr/bin/env bash
# Run only synthetic, local traffic. No provider credentials or production configuration.
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD"
python_bin="${PILOT_PYTHON:-$root/tools/.venv/bin/python}"
export PG_BIN="${PG_BIN:-$(pg_config --bindir)}"
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$root/target}"
export PYTHONUNBUFFERED=1
BABILUS_CONTRACT_REPORT="$(mktemp)"
export BABILUS_CONTRACT_REPORT
trap 'rm -f -- "$BABILUS_CONTRACT_REPORT"' EXIT

if [[ "$(id -u)" == 0 || ! -x "$PG_BIN/initdb" || ! -x "$python_bin" ]]; then
  echo "Use a non-root user, PostgreSQL tools and the tools development environment." >&2
  exit 1
fi
"$python_bin" -m ruff check tests
"$python_bin" -m ruff format --check tests
(
  cargo fmt --all --check
  cargo clippy --locked --workspace --all-targets -- -D warnings
  cargo test --locked --workspace
  cargo build --locked --release --workspace
)
"$python_bin" -m pytest -q tools/database
"$python_bin" -m tests.parity.compare
"$python_bin" -m tests.parity.compare_jobs
for suite in tests/*/check_*.py; do
  echo "Running $suite"
  module="${suite%.py}"
  "$python_bin" -m "${module//\//.}"
done
"$python_bin" -m tests.contract.client
