#!/bin/sh
# Runs this Mac as the shared Cutline server: `cutline serve` on 8001 plus an ngrok tunnel, both as launchd
# agents that restart on crash and on login. The Mac stays awake while plugged in.
#   scripts/host-on-this-mac.sh [ngrok-domain]   start (or restart); domain from dashboard.ngrok.com/domains
#   scripts/host-on-this-mac.sh stop
#   scripts/host-on-this-mac.sh token <name>     add a teammate and print their token
# Tokens live in ~/.cutline/server.env (never in the repo). Data in ~/Library/Application Support/cutline-server.
set -e
cd "$(dirname "$0")/.."
REPO=$(pwd)
HOME_DIR="$HOME/.cutline"
ENV="$HOME_DIR/server.env"
AGENTS="$HOME/Library/LaunchAgents"
DATA="$HOME/Library/Application Support/cutline-server"
UID_NUM=$(id -u)
mkdir -p "$HOME_DIR" "$AGENTS" "$DATA"

new_token() { python3 -c "import secrets; print(secrets.token_urlsafe(24))"; }

stop() {
  for a in server tunnel; do
    launchctl bootout "gui/$UID_NUM/app.cutline.$a" 2>/dev/null || true
    rm -f "$AGENTS/app.cutline.$a.plist"
  done
}

if [ "$1" = "stop" ]; then stop; echo "stopped"; exit 0; fi

if [ "$1" = "token" ]; then
  [ -n "$2" ] || { echo "usage: $0 token <name>"; exit 1; }
  TOK=$(new_token)
  . "$ENV"
  printf 'CUTLINE_TOKENS="%s,%s=%s"\n' "$CUTLINE_TOKENS" "$2" "$TOK" > "$ENV.tmp" && grep -v '^CUTLINE_TOKENS=' "$ENV" >> "$ENV.tmp" && mv "$ENV.tmp" "$ENV"
  chmod 600 "$ENV"
  echo "$2: $TOK   (restart to apply: $0 ${NGROK_DOMAIN:-})"
  exit 0
fi

DOMAIN="$1"
if [ ! -f "$ENV" ]; then
  printf 'CUTLINE_TOKENS="%s=%s"\n' "$(whoami)" "$(new_token)" > "$ENV"
  chmod 600 "$ENV"
fi
grep -v '^NGROK_DOMAIN=' "$ENV" > "$ENV.tmp"; [ -n "$DOMAIN" ] && echo "NGROK_DOMAIN=$DOMAIN" >> "$ENV.tmp"; mv "$ENV.tmp" "$ENV"; chmod 600 "$ENV"

(cd packages/desktop && npm run build >/dev/null)

plist() {  # name, shell command
  cat > "$AGENTS/app.cutline.$1.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>app.cutline.$1</string>
  <key>ProgramArguments</key><array><string>/bin/sh</string><string>-c</string><string>$2</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$HOME_DIR/$1.log</string>
  <key>StandardErrorPath</key><string>$HOME_DIR/$1.log</string>
</dict></plist>
EOF
}

# caffeinate -s keeps the Mac awake (on power) for as long as the server runs.
plist server ". '$ENV'; export CUTLINE_TOKENS CUTLINE_DATA='$DATA'; exec /usr/bin/caffeinate -s '$REPO/.venv/bin/cutline' serve --port 8001"
plist tunnel ". '$ENV'; exec $(command -v ngrok) http 8001 --log stdout \${NGROK_DOMAIN:+--url=https://\$NGROK_DOMAIN}"

for a in server tunnel; do
  launchctl bootout "gui/$UID_NUM/app.cutline.$a" 2>/dev/null || true
  launchctl bootstrap "gui/$UID_NUM" "$AGENTS/app.cutline.$a.plist"
done

for i in $(seq 1 40); do
  URL=$(curl -s localhost:4040/api/tunnels | python3 -c "import sys,json;t=json.load(sys.stdin)['tunnels'];print(t[0]['public_url'] if t else '')" 2>/dev/null || true)
  [ -n "$URL" ] && curl -sf localhost:8001/health >/dev/null && break
  sleep 0.5
done
echo "Cutline server: ${URL:-not up yet, see $HOME_DIR/*.log}"
echo "Tokens: $ENV"
[ -n "$DOMAIN" ] || echo "No ngrok domain given: this address changes on every restart. Claim your free one at dashboard.ngrok.com/domains."
