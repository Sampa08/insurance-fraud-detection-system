"""
tunnel_watchdog.py — keeps a Cloudflare quick tunnel alive permanently.

Runs cloudflared in a loop. If it drops, reconnects within 1 second.
Writes the live URL to .run_logs/tunnel_url.txt so other scripts can read it.

Note: URL changes on each restart (free anonymous Cloudflare tunnels).
"""

import re
import subprocess
import sys
import time
from pathlib import Path

BASE        = Path(__file__).parent
LOGS        = BASE / ".run_logs"
URL_FILE    = LOGS / "tunnel_url.txt"
TUNNEL_LOG  = LOGS / "cloudflared.log"
WATCHDOG_LOG= LOGS / "tunnel_watchdog.log"
CF_BIN      = BASE / "venv/lib/python3.12/site-packages/pycloudflared/cloudflared-linux-amd64"
PORT        = 8000
URL_PATTERN = re.compile(r'https://[a-zA-Z0-9.-]+\.trycloudflare\.com')

LOGS.mkdir(exist_ok=True)


def log(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    with open(WATCHDOG_LOG, "a") as f:
        f.write(line + "\n")


def run_tunnel():
    TUNNEL_LOG.write_text("")
    URL_FILE.unlink(missing_ok=True)

    cmd = [
        str(CF_BIN),
        "tunnel",
        "--url", f"http://127.0.0.1:{PORT}",
        "--loglevel", "info",
        "--no-autoupdate",
    ]

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    url_found = False
    for line_bytes in proc.stdout:
        line = line_bytes.decode("utf-8", errors="replace").strip()
        with open(TUNNEL_LOG, "a") as f:
            f.write(line + "\n")

        if not url_found:
            m = URL_PATTERN.search(line)
            if m:
                url = m.group(0).rstrip("/")
                URL_FILE.write_text(url)
                log(f"✅ Tunnel live: {url}")
                print("", flush=True)
                print("=" * 66, flush=True)
                print(f"  Tunnel URL:  {url}", flush=True)
                print(f"  Claim form:  {url}/claim/", flush=True)
                print(f"  Home:        {url}/", flush=True)
                print(f"  Admin:       {url}/admin/", flush=True)
                print(f"  Internal:    {url}/internal/", flush=True)
                print("=" * 66, flush=True)
                url_found = True

    proc.wait()
    URL_FILE.unlink(missing_ok=True)
    return proc.returncode


attempt = 0
consecutive_failures = 0
log("Tunnel watchdog started (cloudflared).")

while True:
    attempt += 1
    log(f"Tunnel attempt #{attempt}...")
    try:
        code = run_tunnel()
        if code == 0:
            consecutive_failures = 0
            delay = 1
        else:
            consecutive_failures += 1
            delay = 1 if consecutive_failures <= 3 else (5 if consecutive_failures <= 6 else 10)
        log(f"⚠️  Tunnel disconnected (exit {code}). Reconnecting in {delay}s...")
    except Exception as e:
        consecutive_failures += 1
        delay = 1 if consecutive_failures <= 3 else 5
        log(f"⚠️  Error: {e}. Reconnecting in {delay}s...")
    time.sleep(delay)
