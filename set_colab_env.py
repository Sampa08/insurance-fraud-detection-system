#!/usr/bin/env python3
"""
set_colab_env.py — Safely update COLAB_OCR_URL / COLAB_OCR_SECRET in .env

Usage:
    # From the printed Colab banner, just paste the two lines:
    python3 set_colab_env.py \\
        --url "https://brave-clocks-jump.loca.lt" \\
        --secret "fraudguard-ocr-7x9k2p-mbanje"

    # Or update only one of them:
    python3 set_colab_env.py --url "https://new-tunnel-123.loca.lt"
    python3 set_colab_env.py --secret "my-new-secret"

    # Clear the URL (fall back to local OCR only):
    python3 set_colab_env.py --url ""
"""

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV_PATH = ROOT / ".env"


def set_kv(txt: str, k: str, v: str) -> str:
    pat = re.compile(rf"^{re.escape(k)}=.*$", re.MULTILINE)
    new_line = f"{k}={v}"
    if pat.search(txt):
        txt = pat.sub(new_line, txt)
    else:
        if not txt.endswith("\n"):
            txt += "\n"
        txt += new_line + "\n"
    return txt


def main() -> int:
    ap = argparse.ArgumentParser(description="Update COLAB_OCR_* in .env")
    ap.add_argument("--url", help="New COLAB_OCR_URL value (printed by Colab Cell 3)")
    ap.add_argument("--secret", help="New COLAB_OCR_SECRET value (SHARED_SECRET in Cell 1)")
    args = ap.parse_args()

    if args.url is None and args.secret is None:
        ap.print_help()
        print("\nNo changes requested. Pass --url and/or --secret.", file=sys.stderr)
        return 1

    if not ENV_PATH.is_file():
        print(f"ERROR: .env file not found at {ENV_PATH}", file=sys.stderr)
        return 2

    txt = ENV_PATH.read_text()

    if args.url is not None:
        # Defensive clean: strip whitespace, inline backticks (shell quoting
        # accidents), surrounding quotes, then trailing slashes.
        clean_url = args.url
        for bad in ("`", '"', "'"):
            clean_url = clean_url.replace(bad, "")
        clean_url = clean_url.strip().rstrip("/")
        txt = set_kv(txt, "COLAB_OCR_URL", clean_url)
        print(f"set COLAB_OCR_URL = {clean_url or '<empty -> local OCR only>'}")

    if args.secret is not None:
        clean_secret = args.secret
        for bad in ("`", '"', "'", "\n", "\r", "\t"):
            clean_secret = clean_secret.replace(bad, "")
        clean_secret = clean_secret.strip()
        txt = set_kv(txt, "COLAB_OCR_SECRET", clean_secret)
        masked = "*" * 8 + clean_secret[-4:] if clean_secret else "<empty>"
        print(f"set COLAB_OCR_SECRET = {masked}")

    ENV_PATH.write_text(txt)
    print(f"Wrote {ENV_PATH.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
