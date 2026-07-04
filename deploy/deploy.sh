#!/usr/bin/env bash
# Deploy Rally to an Alibaba Cloud ECS instance (Ubuntu, default `ecs-user` login).
#
# One-time server prep: ./deploy/prep.sh (installs uv, /opt/rally, .env, systemd unit).
# Also open port 80 (TCP, source 0.0.0.0/0) in the instance's security group (console).
#
# Every deploy after that:
#   ECS_HOST=ecs-user@<instance-ip> ECS_SSH_KEY=~/.ssh/key.pem ./deploy/deploy.sh

set -euo pipefail

ECS_HOST="${ECS_HOST:?Set ECS_HOST=user@instance-ip}"
ECS_SSH_KEY="${ECS_SSH_KEY:-}"
SSH_CMD="ssh${ECS_SSH_KEY:+ -i $ECS_SSH_KEY}"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"

echo "==> Building frontend locally (node stays off the server)"
(cd "$REPO_ROOT/frontend" && npm run build)

echo "==> Syncing backend + built frontend to $ECS_HOST:/opt/rally"
rsync -az --delete -e "$SSH_CMD" \
    --exclude '.venv' --exclude '*.db*' --exclude '.env' \
    "$REPO_ROOT/backend" "$ECS_HOST:/opt/rally/"
rsync -az --delete -e "$SSH_CMD" "$REPO_ROOT/frontend/dist" "$ECS_HOST:/opt/rally/frontend/"

echo "==> Installing deps and restarting service"
$SSH_CMD "$ECS_HOST" 'cd /opt/rally/backend && uv sync && sudo systemctl restart rally && sudo systemctl --no-pager status rally'

echo "==> Deployed. Smoke test:"
$SSH_CMD "$ECS_HOST" 'curl -s http://127.0.0.1/api/health'
