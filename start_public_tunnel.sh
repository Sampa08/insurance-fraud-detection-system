#!/usr/bin/env bash
# Interactive foreground version — stays in terminal, Ctrl+C to stop.
set -euo pipefail

BASE="$HOME/INSURANCE FRAUD DETECTION SYSTEM v2"
cd "$BASE"
LOGS="$BASE/.run_logs"
CF="$BASE/venv/lib/python3.12/site-packages/pycloudflared/cloudflared-linux-amd64"
mkdir -p "$LOGS"

cleanup() {
  echo "" >&2
  echo "--- Stopping all services ---" >&2
  pkill -f "gunicorn.*fraud_detection_system.wsgi" 2>/dev/null || true
  pkill -f "cloudflared-linux-amd64"               2>/dev/null || true
  echo "Done." >&2
}
trap cleanup EXIT INT TERM HUP

# ── Gunicorn ──────────────────────────────────────────────────────────────────
echo "[1/3] Starting gunicorn on 127.0.0.1:8000..."
pkill -f "gunicorn.*fraud_detection_system.wsgi" 2>/dev/null || true
sleep 1

nohup "$BASE/venv/bin/gunicorn" \
  --workers 2 --threads 4 \
  --bind 127.0.0.1:8000 \
  --timeout 240 \
  --pid "$LOGS/gunicorn.pid" \
  --access-logfile "$LOGS/gunicorn_access.log" \
  --error-logfile  "$LOGS/gunicorn_error.log" \
  fraud_detection_system.wsgi \
  >"$LOGS/gunicorn.out" 2>&1 &
GUNICORN_PID=$!

for i in $(seq 1 30); do
  curl -fsS -o /dev/null http://127.0.0.1:8000/ 2>/dev/null && echo "  gunicorn OK (pid $GUNICORN_PID)" && break
  sleep 1
done
if ! curl -fsS -o /dev/null http://127.0.0.1:8000/ 2>/dev/null; then
  echo "ERROR: gunicorn not ready" >&2; exit 2
fi

# ── Cloudflare tunnel ─────────────────────────────────────────────────────────
echo "[2/3] Starting Cloudflare tunnel..."
TUNNEL_LOG="$LOGS/cloudflared.log"
: > "$TUNNEL_LOG"

nohup "$CF" tunnel \
  --url http://127.0.0.1:8000 \
  --loglevel info \
  --no-autoupdate \
  >"$TUNNEL_LOG" 2>&1 &
CF_PID=$!

echo "[3/3] Waiting for tunnel URL..."
TUNNEL_URL=""
for i in $(seq 1 30); do
  URL=$(grep -oE 'https://[a-zA-Z0-9.-]+\.trycloudflare\.com' "$TUNNEL_LOG" 2>/dev/null | head -1 || true)
  if [ -n "$URL" ]; then TUNNEL_URL="${URL%/}"; break; fi
  sleep 1
done

echo ""
echo "======================================================================"
echo " CLOUDFLARE TUNNEL"
echo "======================================================================"
if [ -n "$TUNNEL_URL" ]; then
  echo "✅ Tunnel URL:   $TUNNEL_URL"
  echo ""
  echo "📱 Share these links:"
  echo "   CLAIM FORM:    $TUNNEL_URL/claim/"
  echo "   Home:          $TUNNEL_URL/"
  echo "   Admin:         $TUNNEL_URL/admin/"
  echo "   Internal:      $TUNNEL_URL/internal/"
else
  echo "⚠️  URL not detected. Check: tail -f $LOGS/cloudflared.log"
fi
echo ""
echo "PIDs: gunicorn=$GUNICORN_PID cloudflared=$CF_PID"
echo "Press Ctrl+C to stop everything."
echo "======================================================================"
echo ""

wait $GUNICORN_PID
