#!/usr/bin/env bash
# Cross-check AMD64 userspace on Linux ARM64 without binfmt registration.
# Preinstall the Rust x86_64-unknown-linux-gnu target, its cross GCC/binutils,
# an x86-64 glibc sysroot, readelf, QEMU user mode and the pilot dependencies.
# Warm the Cargo cache at the root with cargo fetch --locked --target x86_64-unknown-linux-gnu.
# QEMU 10.2.1 works on GB10. QEMU 8.2 can fail reading /proc/self/maps.
set -euo pipefail
umask 077
ulimit -c 0

cd "$(dirname "$0")/../.."
root="$PWD"
target=x86_64-unknown-linux-gnu
python_bin="${PILOT_PYTHON:-$root/tools/.venv/bin/python}"
sysroot="${QEMU_X86_64_SYSROOT:-/usr/x86_64-linux-gnu}"
qemu="${QEMU_X86_64:-qemu-x86_64}"
if [[ "$(uname -sm)" != 'Linux aarch64' || "$(id -u)" == 0 ]]; then
    echo 'Run as an unprivileged user on Linux ARM64.' >&2
    exit 1
fi
if [[ -z "${PG_BIN:-}" ]]; then
    PG_BIN="$(pg_config --bindir)"
fi
export PG_BIN
if [[ ! -x "$PG_BIN/initdb" || ! -x "$python_bin" || ! -f "$sysroot/lib64/ld-linux-x86-64.so.2" ]]; then
    echo 'Check PG_BIN, PILOT_PYTHON and QEMU_X86_64_SYSROOT.' >&2
    exit 1
fi
if ! command -v "$qemu" >/dev/null; then
    echo 'Set QEMU_X86_64 to the QEMU x86-64 user-mode executable.' >&2
    exit 1
fi
qemu="$(realpath "$(command -v "$qemu")")"
sysroot="$(realpath "$sysroot")"
"$qemu" --version

export CARGO_BUILD_TARGET="$target"
export CARGO_TARGET_DIR
CARGO_TARGET_DIR="$(realpath -m "${CARGO_TARGET_DIR:-$root/target}")"
export CC_x86_64_unknown_linux_gnu="${CC_x86_64_unknown_linux_gnu:-x86_64-linux-gnu-gcc}"
export AR_x86_64_unknown_linux_gnu="${AR_x86_64_unknown_linux_gnu:-x86_64-linux-gnu-ar}"
export CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER="${CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER:-$CC_x86_64_unknown_linux_gnu}"

tmp="$(mktemp -d /tmp/babilus-qemu.XXXXXXXX)"
trap 'rm -rf -- "$tmp"' EXIT
mkdir "$tmp/release"
runner="$tmp/runner"
# A QEMU -L sysroot silently remaps "/" while /proc/self/fd still refers
# to the host. Keep paths intact for host telemetry and explicitly select
# the guest loader and libraries. Do not consult the host's ld.so.cache.
loader="$sysroot/lib64/ld-linux-x86-64.so.2"
libraries="$sysroot/lib:$sysroot/lib64:$sysroot/lib/x86_64-linux-gnu:$sysroot/usr/lib/x86_64-linux-gnu"
printf '#!/bin/bash\nexec %q -L / %q --inhibit-cache --library-path %q "$@"\n' \
    "$qemu" "$loader" "$libraries" > "$runner"
chmod 700 "$runner"
export CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_RUNNER="$runner"

(
    cargo build --locked --offline --workspace --target "$target" --release
    cargo test --locked --offline --workspace --target "$target" --release
)

# The pilot deliberately clears its child environment. Use absolute launchers
# so each process retains only the expected argv and its synthetic credentials.
for binary in babilus-gateway babilus-consumer babilus-health; do
    exe="$CARGO_TARGET_DIR/$target/release/$binary"
    if ! LC_ALL=C readelf -h "$exe" | grep -Eq 'Machine:.*Advanced Micro Devices X86-64'; then
        echo "Unexpected architecture for $binary" >&2
        exit 1
    fi
    printf '#!/bin/bash\nexec %q %q "$@"\n' "$runner" "$exe" > "$tmp/release/$binary"
    chmod 700 "$tmp/release/$binary"
    echo "Verified AMD64 ELF for $binary"
done

# check_leases invokes Cargo directly on a private PostgreSQL cluster. It needs
# the real target directory and inherits the same target and QEMU runner.
"$python_bin" -m tests.integration.check_leases
for suite in \
    tests.e2e.check_service \
    tests.performance.check_capacity \
    tests.contract.check_contract \
    tests.parity.check_cloud \
    tests.parity.check_cloud_jobs \
    tests.parity.check_vision \
    tests.parity.check_cloud_vision \
    tests.e2e.check_rollback \
    tests.parity.check_admin \
    tests.parity.check_text; do
    echo "Running $suite with emulated AMD64 Rust services"
    CARGO_TARGET_DIR="$tmp" "$python_bin" -m "$suite"
done
echo 'Emulated AMD64 checks passed. Native image and performance checks remain separate.'
