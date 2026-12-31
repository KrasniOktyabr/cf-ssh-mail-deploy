#!/usr/bin/env bash
# One-shot deploy: Cloudflare SSH tunnel + email notification on change.
# Usage: ./deploy.sh [--mail-to EMAIL]
# Requires: cloudflared, python3, git, curl
set -euo pipefail

MAIL_TO="${1:-max.pwr.3316@gmail.com}"
if [ "${1:-}" = "--mail-to" ]; then MAIL_TO="${2:-max.pwr.3316@gmail.com}"; fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICE_NAME="cloudflared-ssh-tunnel"
STATE_FILE="$HOME/.cf_local_tunnel_url"
GMAIL_PY="$HOME/gmail.py"
TOKENS="$HOME/.gmail_tokens.json"

echo "=== CF SSH Tunnel + Mail Deploy ==="
echo "Mail target: $MAIL_TO"

# 1. Install cloudflared if missing
if ! command -v cloudflared &>/dev/null; then
  echo "[1/5] Installing cloudflared..."
  mkdir -p "$HOME/.local/bin"
  curl -L -o "$HOME/.local/bin/cloudflared" https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64
  chmod +x "$HOME/.local/bin/cloudflared"
  export PATH="$HOME/.local/bin:$PATH"
else
  echo "[1/5] cloudflared already installed: $(cloudflared --version 2>&1 | head -1)"
fi

# 2. Install gmail.py + tokens if missing
if [ ! -f "$GMAIL_PY" ]; then
  echo "[2/5] Installing gmail.py..."
  cp "$SCRIPT_DIR/gmail.py" "$GMAIL_PY"
  chmod +x "$GMAIL_PY"
else
  echo "[2/5] gmail.py exists"
fi

if [ ! -f "$TOKENS" ]; then
  echo "[2/5] WARNING: No Gmail tokens at $TOKENS"
  echo "       Run: python3 $GMAIL_PY auth"
  echo "       Then re-run this script."
  exit 1
else
  echo "[2/5] Gmail tokens exist"
fi

# 3. Create systemd user service
echo "[3/5] Creating systemd service..."
mkdir -p "$HOME/.config/systemd/user"
cat > "$HOME/.config/systemd/user/${SERVICE_NAME}.service" << EOF
[Unit]
Description=Cloudflare quick tunnel for SSH
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=$(command -v cloudflared) tunnel --no-autoupdate --url ssh://localhost:22
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now "$SERVICE_NAME"

# 4. Create email watcher script
echo "[4/5] Creating email watcher..."
mkdir -p "$HOME/.local/bin"
cat > "$HOME/.local/bin/cf_tunnel_email.sh" << 'WATEOF'
#!/usr/bin/env bash
set -u
STATE_FILE="$HOME/.cf_local_tunnel_url"
MAIL_TO="__MAIL_TO__"
GMAIL_PY="$HOME/gmail.py"

NEW_URL=$(journalctl --user -u cloudflared-ssh-tunnel.service --no-pager 2>/dev/null | grep -oE "https://[a-z0-9-]+\.trycloudflare\.com" | tail -1 | tr -d '[:space:]')
[ -z "$NEW_URL" ] && exit 0

OLD_URL=""
[ -f "$STATE_FILE" ] && OLD_URL=$(cat "$STATE_FILE")
[ "$NEW_URL" = "$OLD_URL" ] && exit 0

echo "$NEW_URL" > "$STATE_FILE"
HOST=$(echo "$NEW_URL" | sed 's|https://||')

SUBJECT="Cloudflare Tunnel: новый адрес SSH"
BODY="Адрес туннеля изменился.

Текущий URL: $NEW_URL

=== Как подключиться ===

ssh -o ProxyCommand=\"cloudflared access ssh --hostname %h\" user@$HOST

=== Если есть ~/.ssh/config ===
Обнови HostName на: $HOST
Потом: ssh alias

=== Быстрый тест ===
ssh -o ProxyCommand=\"cloudflared access ssh --hostname %h\" -o StrictHostKeyChecking=no user@$HOST"

/usr/bin/env python3 "$GMAIL_PY" send "$MAIL_TO" "$SUBJECT" --body "$BODY" >/dev/null 2>&1
exit 0
WATEOF

sed -i "s|__MAIL_TO__|$MAIL_TO|" "$HOME/.local/bin/cf_tunnel_email.sh"
chmod +x "$HOME/.local/bin/cf_tunnel_email.sh"

# 5. Add to crontab (every 2 min)
echo "[5/5] Adding cron job..."
CRON_LINE="*/2 * * * * $HOME/.local/bin/cf_tunnel_email.sh"
( crontab -l 2>/dev/null | grep -v "cf_tunnel_email" ; echo "$CRON_LINE" ) | crontab -

echo ""
echo "=== DONE ==="
echo "Tunnel service: systemctl --user status $SERVICE_NAME"
echo "Email watcher:  ~/.local/bin/cf_tunnel_email.sh (cron every 2 min)"
echo "Current URL:    $(journalctl --user -u $SERVICE_NAME --no-pager 2>/dev/null | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -1)"
echo ""
echo "To test: ssh -o ProxyCommand='cloudflared access ssh --hostname %h' user@<URL>"