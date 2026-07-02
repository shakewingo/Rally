#!/usr/bin/env bash
# Deploy Rally to an Alibaba Cloud ECS instance (Ubuntu).
#
# One-time server prep (as root on the instance):
#   adduser --system --group rally && mkdir -p /opt/rally && chown rally:rally /opt/rally
#   curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh
#   # then: create /opt/rally/backend/.env from backend/.env.example (real key),
#   # install deploy/rally.service (see header of that file),
#   # and open port 80 in the ECS security group.
#
# Every deploy after that:
#   ECS_HOST=root@<instance-ip> ./deploy/deploy.sh

set -euo pipefail

ECS_HOST="${ECS_HOST:?Set ECS_HOST=user@instance-ip}"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"

echo "==> Building frontend locally (node stays off the server)"
(cd "$REPO_ROOT/frontend" && npm run build)

echo "==> Syncing backend + built frontend to $ECS_HOST:/opt/rally"
rsync -az --delete \
    --exclude '.venv' --exclude '*.db*' --exclude '.env' \
    "$REPO_ROOT/backend" "$ECS_HOST:/opt/rally/"
rsync -az --delete "$REPO_ROOT/frontend/dist" "$ECS_HOST:/opt/rally/frontend/"

echo "==> Installing deps and restarting service"
ssh "$ECS_HOST" 'cd /opt/rally/backend && uv sync && systemctl restart rally && systemctl --no-pager status rally'

echo "==> Deployed. Smoke test:"
ssh "$ECS_HOST" 'curl -s http://127.0.0.1/api/health'
