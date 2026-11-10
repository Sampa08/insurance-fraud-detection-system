#!/usr/bin/env bash
set -euo pipefail

BASE="$HOME/INSURANCE FRAUD DETECTION SYSTEM v2"
cd "$BASE"
LOGS="$BASE/.run_logs"
mkdir -p "$LOGS"
PID_FILE="$LOGS/services.pids"

# Kill anything stale
pkill -9 -f "gunicorn.*fraud_detection_system.wsgi" 2>/dev/null || true
pkill -9 -f "cloudflared-linux-amd64"               2>/dev/null || true
pkill -9 -f "tunnel_watchdog.py"                    2>/dev/null || true
pkill -9 -f "ssh.*serveo.net"                       2>/dev/null || true
sleep 1

# ── 1. Gunicorn ───────────────────────────────────────────────────────────────
echo "[1/2] Starting gunicorn..."
nohup "$BASE/venv/bin/gunicorn" \
  --workers 2 --threads 4 \
  --bind 127.0.0.1:8000 \
  --timeout 240 \
  --access-logfile "$LOGS/gunicorn_access.log" \
  --error-logfile  "$LOGS/gunicorn_error.log" \
  fraud_detection_system.wsgi \
  </dev/null >"$LOGS/gunicorn.out" 2>&1 &
disown
sleep 1
GUNICORN_PID=$(pgrep -f "gunicorn.*fraud_detection_system.wsgi" | head -n1)
echo "  gunicorn pid: $GUNICORN_PID"

for i in $(seq 1 30); do
  curl -fsS -o /dev/null http://127.0.0.1:8000/ 2>/dev/null && echo "  gunicorn OK after ${i}s" && break
  sleep 1
done
if ! curl -fsS -o /dev/null http://127.0.0.1:8000/ 2>/dev/null; then
  echo "ERROR: gunicorn not ready" >&2; exit 2
fi

# ── 2. Cloudflare tunnel watchdog ─────────────────────────────────────────────
echo "[2/2] Starting Cloudflare tunnel watchdog..."
nohup "$BASE/venv/bin/python" "$BASE/tunnel_watchdog.py" \
  </dev/null >"$LOGS/tunnel_watchdog.log" 2>&1 &
disown
WATCHDOG_PID=$!
echo "  watchdog pid: $WATCHDOG_PID"

echo "$GUNICORN_PID $WATCHDOG_PID" > "$PID_FILE"

# ── Wait for URL ──────────────────────────────────────────────────────────────
echo "  Waiting for tunnel URL..."
URL_FILE="$LOGS/tunnel_url.txt"
for i in $(seq 1 30); do
  [ -s "$URL_FILE" ] && break
  sleep 1
done

if [ -s "$URL_FILE" ]; then
  TUNNEL_URL="$(cat "$URL_FILE")"
  echo ""
  echo "======================================================================"
  echo " ✅ CLOUDFLARE TUNNEL IS LIVE"
  echo "======================================================================"
  echo "  Tunnel URL:  $TUNNEL_URL"
  echo "  (URL changes on each restart)"
  echo ""
  echo " 📱 LINKS TO SHARE:"
  echo "   👉 CLAIM FORM:  $TUNNEL_URL/claim/"
  echo "   👉 Home:        $TUNNEL_URL/"
  echo "   👉 Admin:       $TUNNEL_URL/admin/"
  echo "   👉 Internal:    $TUNNEL_URL/internal/"
  echo ""
  echo " 🔄 Auto-reconnects if tunnel drops."
  echo " 🛑 To stop: bash stop_tunnel.sh"
  echo "======================================================================"
else
  echo "Watchdog started. URL not ready yet — check:"
  echo "   tail -f $LOGS/tunnel_watchdog.log"
fi
