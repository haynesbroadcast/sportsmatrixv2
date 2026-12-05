#!/usr/bin/env bash
# One-time opt-in: install a narrow updater service and its authentication token.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
if [[ "$EUID" -eq 0 ]]; then echo "Run as the scoreboard user, not root." >&2; exit 1; fi
USER_NAME="$(id -un)"
[[ "$USER_NAME" =~ ^[a-z_][a-z0-9_-]*$ ]] || { echo "Unexpected username" >&2; exit 1; }
[[ -f .env && -x .venv/bin/python ]] || { echo "Install SportsMatrix first." >&2; exit 1; }
[[ -x /usr/bin/systemctl ]] || { echo "systemctl missing." >&2; exit 1; }
[[ "$ROOT" != *" "* ]] || { echo "Install path cannot contain spaces." >&2; exit 1; }

if ! grep -q '^SPORTSMATRIX_UPDATE_TOKEN=' .env; then
  TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
  printf '\nSPORTSMATRIX_UPDATE_TOKEN=%s\n' "$TOKEN" >> .env
  chmod 600 .env
  printf '\nSAVE THIS UPDATE PASSWORD (shown once): %s\n\n' "$TOKEN"
else
  echo "Existing update password retained in .env."
fi

UNIT="$(mktemp)"
RULES="$(mktemp)"
trap 'rm -f "$UNIT" "$RULES"' EXIT
cat > "$UNIT" <<EOF
[Unit]
Description=SportsMatrix V2 approved software updater
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=$USER_NAME
WorkingDirectory=$ROOT
EnvironmentFile=$ROOT/.env
ExecStart=$ROOT/.venv/bin/python -m sportsmatrix.updater apply
TimeoutStartSec=600

[Install]
WantedBy=multi-user.target
EOF
cat > "$RULES" <<EOF
$USER_NAME ALL=(root) NOPASSWD: /usr/bin/systemctl --no-block start sportsmatrix-v2-update.service, /usr/bin/systemctl restart sportsmatrix-v2-worker.service, /usr/bin/systemctl restart sportsmatrix-v2-web.service
EOF
sudo visudo -cf "$RULES"
sudo install -m 0644 "$UNIT" /etc/systemd/system/sportsmatrix-v2-update.service
sudo install -m 0440 "$RULES" /etc/sudoers.d/sportsmatrix-v2-update
sudo systemctl daemon-reload
sudo systemctl restart sportsmatrix-v2-web.service
echo "Updater installed. Open Control Room > System > Update Firmware."
