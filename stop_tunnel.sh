#!/usr/bin/env bash
BASE="$HOME/INSURANCE FRAUD DETECTION SYSTEM v2"
PIDS="$BASE/.run_logs/services.pids"
echo "Stopping services..."
pkill -9 -f "gunicorn.*fraud_detection_system.wsgi" 2>/dev/null || true
pkill -9 -f "ssh.*serveo.net"                       2>/dev/null || true
pkill -9 -f "cloudflared-linux-amd64"               2>/dev/null || true
pkill -9 -f "tunnel_watchdog.py"                    2>/dev/null || true
pkill -9 -f "ssh.*localhost.run"                    2>/dev/null || true
pkill -9 -f "npx.*localtunnel\|lt --port"           2>/dev/null || true
[ -f "$PIDS" ] && rm -f "$PIDS" || true
sleep 1
echo "Done. Remaining processes:"
pgrep -af "gunicorn|serveo|cloudflared|localtunnel" || echo "  (none)"
