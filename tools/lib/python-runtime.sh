#!/bin/sh
# Shared by the Python images. BuildKit mounts uv only during installation.
set -eu
uid=$1
gid=$2
shift 2

export DEBIAN_FRONTEND=noninteractive
apt-get update --error-on=any
apt-get -y --no-install-recommends upgrade
apt-get -y --no-install-recommends install ca-certificates libstdc++6 "$@"
rm -rf /var/lib/apt/lists/*

# Preserve the configured service UID and GID.
if id ubuntu >/dev/null 2>&1; then
    userdel -r ubuntu
fi
groupadd --gid "$gid" appuser
useradd --uid "$uid" --gid appuser --create-home --no-log-init \
    --home-dir /home/appuser --shell /usr/sbin/nologin appuser

UV_PYTHON_BIN_DIR=/usr/local/bin uv python install --default 3.11.18
# Only the isolated interpreter in this layer is modified. No installers ship in its site-packages.
python -m pip uninstall --break-system-packages --disable-pip-version-check -y setuptools pip
