#!/usr/bin/env bash
# One-time ECS server prep for Rally. Run from the repo root on your laptop:
#   ECS_HOST=ecs-user@<instance-ip> ECS_SSH_KEY=~/.ssh/key.pem ./deploy/prep.sh
#
# Expects QWENCLOUD_API_KEY in the local environment — it is written to the
# server's /opt/rally/backend/.env (never committed anywhere).
#
# Idempotent: safe to re-run.

set -euo pipefail

ECS_HOST="${ECS_HOST:?Set ECS_HOST=user@instance-ip}"
ECS_SSH_KEY="${ECS_SSH_KEY:-}"
SSH_CMD="ssh${ECS_SSH_KEY:+ -i $ECS_SSH_KEY}"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
: "${QWENCLOUD_API_KEY:?Set QWENCLOUD_API_KEY (the DashScope key to install on the server)}"

echo "==> Installing uv + creating /opt/rally (owned by login user)"
$SSH_CMD "$ECS_HOST" '
    set -euo pipefail
    command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sudo env UV_INSTALL_DIR=/usr/local/bin sh
    sudo mkdir -p /opt/rally/backend
    sudo chown -R "$USER" /opt/rally
'

echo "==> Writing /opt/rally/backend/.env"
{
  printf 'QWENCLOUD_API_KEY=%s\n' "$QWENCLOUD_API_KEY"
  for v in QWEN_VL_MODEL QWEN_VL_FPS OSS_ENDPOINT OSS_BUCKET OSS_ACCESS_KEY_ID OSS_ACCESS_KEY_SECRET; do
    [ -n "${!v:-}" ] && printf '%s=%s\n' "$v" "${!v}"
  done
} | $SSH_CMD "$ECS_HOST" 'cat > /opt/rally/backend/.env && chmod 600 /opt/rally/backend/.env'

echo "==> Installing systemd unit"
$SSH_CMD "$ECS_HOST" 'cat | sudo tee /etc/systemd/system/rally.service >/dev/null && sudo systemctl daemon-reload && sudo systemctl enable rally' \
    < "$REPO_ROOT/deploy/rally.service"

echo "==> Server prep done. Now run: ECS_HOST=$ECS_HOST ./deploy/deploy.sh"
echo "    (and make sure port 80 TCP is open in the ECS security group)"
