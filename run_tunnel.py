"""
run_tunnel.py — starts a Cloudflare quick tunnel on port 8000.

Usage:
    python run_tunnel.py

Uses the cloudflared binary bundled with pycloudflared.
URL changes on each restart (free anonymous Cloudflare tunnels).
"""

import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

BASE        = Path(__file__).parent
CF_BIN      = BASE / "venv/lib/python3.12/site-packages/pycloudflared/cloudflared-linux-amd64"
PORT        = 8000
URL_PATTERN = re.compile(r'https://[a-zA-Z0-9.-]+\.trycloudflare\.com')

tunnel_url = None
proc = None


def tail_output(stream):
    global tunnel_url
    for raw in stream:
        line = raw.decode("utf-8", errors="replace").strip()
        if not tunnel_url:
            m = URL_PATTERN.search(line)
            if m:
                tunnel_url = m.group(0).rstrip("/")
                _print_banner()


def _print_banner():
    u = tunnel_url
    print("=" * 70, flush=True)
    print("CLOUDFLARE TUNNEL ACTIVE", flush=True)
    print(f"Tunnel URL:      {u}", flush=True)
    print("", flush=True)
    print("Shareable links (send via SMS/WhatsApp/email):", flush=True)
    print(f"  Home page:         {u}/", flush=True)
    print(f"  DIRECT CLAIM FORM: {u}/claim/            <-- RECOMMENDED", flush=True)
    print(f"  Short link 1:      {u}/submit/", flush=True)
    print(f"  Short link 2:      {u}/file-a-claim/", flush=True)
    print("", flush=True)
    print("Note: URL changes on each restart.", flush=True)
    print("=" * 70, flush=True)


def _stop(signum, frame):
    print("\nShutting down tunnel...", flush=True)
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    sys.exit(0)


signal.signal(signal.SIGINT, _stop)
signal.signal(signal.SIGTERM, _stop)

print(f"Starting Cloudflare tunnel on port {PORT}...", flush=True)

cmd = [
    str(CF_BIN),
    "tunnel",
    "--url", f"http://127.0.0.1:{PORT}",
    "--loglevel", "info",
    "--no-autoupdate",
]

try:
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
except FileNotFoundError:
    print(f"ERROR: cloudflared binary not found at {CF_BIN}", flush=True)
    sys.exit(1)

reader = threading.Thread(target=tail_output, args=(proc.stdout,), daemon=True)
reader.start()

deadline = time.time() + 30
while not tunnel_url and time.time() < deadline:
    if proc.poll() is not None:
        print("ERROR: cloudflared process exited unexpectedly.", flush=True)
        sys.exit(1)
    time.sleep(0.5)

if not tunnel_url:
    print("WARNING: tunnel started but URL not detected after 30s.", flush=True)

while proc.poll() is None:
    time.sleep(5)

print("Tunnel process exited.", flush=True)
