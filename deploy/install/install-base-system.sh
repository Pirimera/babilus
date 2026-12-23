#!/usr/bin/env bash
# Base system packages for fresh Babilus device install.
# Run after OS setup (Faz 2 in docs/deployment/fresh-install.md)
set -euo pipefail

echo "==> Babilus base system install"

if [[ $EUID -ne 0 ]]; then
  echo "Run with sudo: sudo $0"
  exit 1
fi

apt update
apt install -y \
  curl wget git jq unzip \
  ca-certificates gnupg lsb-release \
  ufw htop nvtop \
  openssl

# Docker (skip if already installed)
if ! command -v docker >/dev/null 2>&1; then
  echo "==> Installing Docker..."
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg | \
    gpg --dearmor -o /etc/apt/keyrings/docker.gpg
  chmod a+r /etc/apt/keyrings/docker.gpg

  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
    https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
    > /etc/apt/sources.list.d/docker.list

  apt update
  apt install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
fi

# NVIDIA Container Toolkit (skip if nvidia-smi missing — DGX should have drivers)
if command -v nvidia-smi >/dev/null 2>&1 && ! command -v nvidia-ctk >/dev/null 2>&1; then
  echo "==> Installing NVIDIA Container Toolkit..."
  curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | \
    gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg

  curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list | \
    sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
    > /etc/apt/sources.list.d/nvidia-container-toolkit.list

  apt update
  apt install -y nvidia-container-toolkit
  nvidia-ctk runtime configure --runtime=docker
  systemctl restart docker
fi

echo ""
echo "==> Base system install complete"
echo ""
echo "Next steps (as babilus user):"
echo "  1. usermod -aG docker babilus && newgrp docker"
echo "  2. docker run hello-world"
echo "  3. nvidia-smi"
echo "  4. Continue with docs/deployment/fresh-install.md Faz 3"
