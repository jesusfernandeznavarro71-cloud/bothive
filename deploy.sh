#!/usr/bin/env bash
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
  echo "Run with sudo: sudo bash deploy.sh" >&2
  exit 1
fi

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

apt-get update
apt-get install -y docker.io
if apt-cache show docker-compose-v2 >/dev/null 2>&1; then
  apt-get install -y docker-compose-v2
else
  apt-get install -y docker-compose
fi
systemctl enable --now docker

mkdir -p data

if docker compose version >/dev/null 2>&1; then
  COMPOSE=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
  COMPOSE=(docker-compose)
else
  echo "Docker Compose was not installed." >&2
  exit 1
fi

"${COMPOSE[@]}" up -d --build

if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
  ufw allow 12000/tcp || true
fi

PUBLIC_IP="$(curl -fsS --max-time 5 https://api.ipify.org 2>/dev/null || hostname -I | awk '{print $1}')"
echo
echo "BotHive is running."
echo "Panel: http://${PUBLIC_IP}:12000"
echo "Logs:  ${COMPOSE[*]} logs -f"
echo "Open TCP 12000 in your cloud provider's firewall/security list too."
