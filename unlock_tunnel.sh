#!/usr/bin/env bash
# Unlocks the Serveo subdomain when it gets stuck.
# Run this whenever the tunnel fails with "remote port forwarding failed".

echo "Killing all SSH tunnel processes..."
pkill -9 -f "ssh.*serveo.net"      2>/dev/null || true
pkill -9 -f "tunnel_watchdog.py"   2>/dev/null || true

echo "Waiting 40s for Serveo to release the subdomain..."
for i in $(seq 1 8); do
  echo "  ${i}/8..."
  sleep 5
done

echo "Testing if subdomain is free..."
LOGF="/tmp/unlock_test.log"; : > "$LOGF"
nohup ssh -i ~/.ssh/id_ed25519 \
    -o StrictHostKeyChecking=no \
    -o ExitOnForwardFailure=yes \
    -o PasswordAuthentication=no \
    -o ConnectTimeout=10 \
    -R insuranceclaims:80:localhost:8000 \
    serveo.net > "$LOGF" 2>&1 &
SPID=$!
sleep 8
RESULT=$(cat "$LOGF")
kill $SPID 2>/dev/null; wait $SPID 2>/dev/null || true
pkill -9 -f "ssh.*serveo" 2>/dev/null || true
rm -f "$LOGF"

if echo "$RESULT" | grep -q "Forwarding HTTP"; then
  echo ""
  echo "✅ Subdomain is free. Run: bash launch_tunnel.sh"
else
  echo ""
  echo "⚠️  Still locked. Wait another minute and try again:"
  echo "   bash unlock_tunnel.sh"
fi
