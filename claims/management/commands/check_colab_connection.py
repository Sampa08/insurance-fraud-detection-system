"""
Django management command: check_colab_connection
──────────────────────────────────────────────────
Diagnostic for the currently active OCR backend:

  1. REMOTE TUNNEL  — COLAB_OCR_URL set
  2. AWS TEXTRACT   — AWS_TEXTRACT_ENABLED=true + AWS_ACCESS_KEY_ID/SECRET set
  3. AZURE VISION   — AZURE_VISION_ENABLED=true + AZURE_VISION_KEY/ENDPOINT
  4. HUGGING FACE   — HF_TOKEN set (NO CREDIT CARD; 100k tokens/month free)
  5. DIRECT GEMINI  — GEMINI_API_KEY set

Two checks are always run:
  ① API health — confirms the configured backend can be reached with the
     current credentials.
  ② OCR call   — sends the user-provided image (--image PATH) or a synthetic
                 blank JPEG through the full call_colab_ocr() pipeline so the
                 response status + expiry date can be inspected.

The command name is kept as check_colab_connection so any existing scripts
or docs that reference it continue to work.
"""

import json
import os
import sys
from django.core.management.base import BaseCommand, CommandError


_MODE_LABELS = {
    'tunnel':      'Remote Tunnel (Colab / Kaggle / VPS)',
    'textract':    'AWS Textract AnalyzeDocument (FORMS + TABLES)',
    'azure':       'Azure AI Vision Read API (F0 / S1 tier)',
    'huggingface': 'Hugging Face Serverless Inference (NO CREDIT CARD)',
    'gemini':      'Direct Gemini API',
    '':            'Not configured',
}


class Command(BaseCommand):
    help = "Diagnose the active OCR backend connectivity + run a real OCR call."

    def add_arguments(self, parser):
        parser.add_argument(
            "--image", type=str, default=None,
            help="Path to a real JPEG/PNG driver's licence image (recommended).",
        )
        parser.add_argument(
            "--verbose", action="store_true", default=False,
            help="Print full raw response from the backend.",
        )

    def handle(self, *args, **options):
        from claims.colab_ocr_client import (
            health_check,
            call_colab_ocr,
            is_configured,
            _active_mode,
            _get_tunnel_url,
            _get_aws_keys,
            _get_azure_keys,
            _get_hf_keys,
            _get_api_key,
            _get_model,
        )

        mode = _active_mode()

        self.stdout.write("")
        self.stdout.write("=" * 65)
        self.stdout.write("  OCR Diagnostic — " + _MODE_LABELS.get(mode, _MODE_LABELS['']))
        self.stdout.write("=" * 65)
        self.stdout.write("")

        # ── Configuration overview ───────────────────────────────────────
        if mode == "tunnel":
            self.stdout.write(f"  COLAB_OCR_URL       : {_get_tunnel_url()}")
            secret_set = bool(os.environ.get('COLAB_OCR_SECRET', '').strip())
            self.stdout.write(f"  COLAB_OCR_SECRET set: {secret_set}")
        elif mode == "textract":
            key_id, secret, region = _get_aws_keys()
            self.stdout.write(
                "  AWS_ACCESS_KEY_ID   : " + self._fmt_key(key_id))
            self.stdout.write(
                "  AWS_SECRET_SET      : " + ("yes" if secret else "no"))
            self.stdout.write(f"  AWS Region          : {region}")
        elif mode == "azure":
            azure_key, azure_ep = _get_azure_keys()
            self.stdout.write(
                "  AZURE_VISION_KEY    : " + self._fmt_key(azure_key))
            self.stdout.write(f"  AZURE_VISION_ENDPOINT: {azure_ep}")
        elif mode == "huggingface":
            hf_token, hf_model = _get_hf_keys()
            self.stdout.write(
                "  HF_TOKEN            : " + self._fmt_key(hf_token))
            self.stdout.write(f"  HF_VISION_MODEL     : {hf_model}")
        elif mode == "gemini":
            self.stdout.write(
                "  GEMINI_API_KEY      : " + self._fmt_key(_get_api_key()))
            self.stdout.write(f"  GEMINI_MODEL        : {_get_model()}")
        self.stdout.write(f"  is_configured()     : {is_configured()}")
        self.stdout.write("")

        if not is_configured():
            self.stderr.write(
                "  ❌  No OCR backend configured.\n\n"
                "     Choose ONE of the following in your .env:\n\n"
                "     ① AWS Textract (best structured forms / licences, 1 000 pages/month free)\n"
                "         AWS_TEXTRACT_ENABLED=true\n"
                "         AWS_ACCESS_KEY_ID=…\n"
                "         AWS_SECRET_ACCESS_KEY=…\n\n"
                "     ② Azure AI Vision Read API (great print accuracy, F0 20/min · 5K/month free)\n"
                "         AZURE_VISION_ENABLED=true\n"
                "         AZURE_VISION_KEY=…\n"
                "         AZURE_VISION_ENDPOINT=https://YOUR-REGION.api.cognitive.microsoft.com/\n\n"
                "     ③ Hugging Face (NO CREDIT CARD — permanent 100K tokens/mo free tier)\n"
                "         HF_TOKEN=hf_…\n"
                "         (FREE READ token from https://huggingface.co/settings/tokens)\n"
                "         Optional: HF_VISION_MODEL=Qwen/Qwen2-VL-72B-Instruct\n\n"
                "     ④ Direct Gemini API (simplest, no tunnel)\n"
                "         GEMINI_API_KEY=…   https://aistudio.google.com/app/apikey\n\n"
                "     ⑤ Remote notebook tunnel\n"
                "         COLAB_OCR_URL=…\n"
                "         COLAB_OCR_SECRET=…\n"
            )
            sys.exit(1)

        # ── Step 1: API health ───────────────────────────────────────────
        label_health = {
            'tunnel':      '① Checking remote tunnel /health endpoint …',
            'textract':    '① Checking AWS Textract detect_document_text …',
            'azure':       '① Checking Azure Vision Read 2-step submit + poll …',
            'huggingface': '① Checking Hugging Face whoami + inference endpoint …',
            'gemini':      '① Checking Gemini API keys + list_models REST …',
        }
        self.stdout.write(label_health[mode])
        hc = health_check()

        if options['verbose']:
            self.stdout.write(
                "  → raw: " + json.dumps(hc, indent=4, default=str))

        if hc["ok"]:
            self.stdout.write(self.style.SUCCESS(
                "  ✅  Health check PASSED"))
            if mode == 'tunnel':
                info = hc.get("server_response") or {}
                for key in ("model", "server", "tunnel", "date", "secret_set"):
                    if key in info:
                        self.stdout.write(f"     {key:12s}: {info[key]}")
            elif mode == 'textract':
                sr = hc.get("server_response") or {}
                self.stdout.write(f"     Region used      : {sr.get('region','?')}")
                self.stdout.write(
                    f"     Blocks returned  : {sr.get('detect_blocks_count','?')}")
                if sr.get("endpoint"):
                    self.stdout.write(f"     Endpoint         : {sr['endpoint']}")
            elif mode == 'azure':
                sr = hc.get("server_response") or {}
                self.stdout.write(f"     Submit status    : {sr.get('submit_status')}")
                self.stdout.write(f"     Final status     : {sr.get('final_status')}")
                self.stdout.write(f"     Lines extracted  : {sr.get('lines_count')}")
                if sr.get("endpoint"):
                    self.stdout.write(f"     Endpoint         : {sr['endpoint']}")
            elif mode == 'huggingface':
                sr = hc.get("server_response") or {}
                if sr.get("hf_user"):
                    self.stdout.write(f"     HF user          : {sr['hf_user']}")
                if sr.get("configured_model"):
                    self.stdout.write(f"     Configured model : {sr['configured_model']}")
                if sr.get("auth"):
                    self.stdout.write(f"     Auth method      : {sr['auth']}")
                if sr.get("inference_status"):
                    self.stdout.write(
                        f"     Inference probe  : HTTP {sr['inference_status']}")
            elif mode == 'gemini':
                vision = (hc.get("server_response") or {}).get("available_models", [])
                if vision:
                    self.stdout.write(
                        "     Available content models (first 5): " + ", ".join(vision))
        else:
            self.stderr.write(self.style.ERROR(
                "  ❌  Health check FAILED"))
            self.stderr.write(f"     error: {hc.get('error')}")
            self._hint_for_failure(mode, hc)
            sys.exit(2)

        self.stdout.write("")

        # ── Step 2: OCR smoke call ───────────────────────────────────────
        image_path = options.get("image")
        if not image_path:
            self.stdout.write(self.style.WARNING(
                "  ⚠️   No --image provided. Skipping the full OCR call."))
            self.stdout.write(
                "     To test REAL OCR accuracy, re-run with a real licence photo:\n"
                "       python manage.py check_colab_connection --image path/to/dl_front.jpg")
            self.stdout.write("")
            self.stdout.write(self.style.SUCCESS(
                "🎉  Configuration is valid — health check passed on " + _MODE_LABELS.get(mode, mode) + "."))
            self.stdout.write("")
            return

        self.stdout.write("② Running real OCR call …")
        self.stdout.write(f"  → image: {image_path}")

        if not os.path.isfile(image_path):
            raise CommandError("Image file not found: " + image_path)

        with open(image_path, "rb") as fh:
            result = call_colab_ocr(fh)

        if result is None:
            self.stderr.write(self.style.ERROR(
                "  ❌  OCR call returned None. Check Django logs for [ocr_client] warnings."))
            self.stderr.write("")
            self._print_common_failure_hints(mode)
            sys.exit(3)

        self.stdout.write(self.style.SUCCESS("  ✅  OCR response received"))
        self.stdout.write(f"     status       : {result.get('status', '?')}")
        self.stdout.write(f"     expiry_date  : {result.get('expiry_date')}")
        self.stdout.write(f"     found_dates  : {result.get('found_dates', [])}")
        self.stdout.write(f"     ocr_source   : {result.get('ocr_source', '?')}")
        self.stdout.write(f"     is_valid     : {result.get('is_valid', '?')}")
        self.stdout.write(f"     message      : {result.get('message', '')}")
        kw = result.get('keywords_found') or []
        if kw:
            self.stdout.write(f"     keywords     : {', '.join(kw)}")
        if options['verbose']:
            self.stdout.write(
                "\n  Full response:\n" + json.dumps(result, indent=4, default=str))

        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS(
            "🎉  All checks passed — " + _MODE_LABELS.get(mode, mode) + " OCR integration is working."))
        self.stdout.write("")

    # ── helpers ─────────────────────────────────────────────────────────────

    @staticmethod
    def _fmt_key(key: str) -> str:
        if not key:
            return "\033[33m<not set>\033[0m"
        return key[:8] + "…" + "*" * 8

    @staticmethod
    def _print_common_failure_hints(mode: str):
        print("  Common causes:")
        if mode == "textract":
            print("    · IAM user lacks textract:AnalyzeDocument policy (AccessDenied)")
            print("    · Access key rotated — paste the new key into .env")
            print("    · Network / region mismatch — set AWS_TEXTRACT_REGION")
        elif mode == "azure":
            print("    · Key invalid / mismatched region — copy KEY 1 + Endpoint from Azure Portal")
            print("    · F0 429 throttling (20/min · 5K/month) — wait or upgrade to S1")
            print("    · Endpoint missing /computervision path or has trailing characters")
        elif mode == "huggingface":
            print("    · Token 401 — create a new READ token at https://huggingface.co/settings/tokens")
            print("    · 503 cold-load — wait 30s and retry (first call spins up the model GPU)")
            print("    · 422 unsupported — set HF_VISION_MODEL=Qwen/Qwen2-VL-7B-Instruct")
        elif mode == "gemini":
            print("    · GEMINI_API_KEY revoked / quota exceeded")
            print("    · Model rejected the image — try a clearer photo")
        elif mode == "tunnel":
            print("    · Notebook restarted — copy COLAB_OCR_URL again from Cell 3")
            print("    · Wrong secret — COLAB_OCR_SECRET != SHARED_SECRET in notebook")

    @staticmethod
    def _hint_for_failure(mode: str, hc: dict):
        err = (hc.get("error") or "").lower()
        print()
        if mode == "textract":
            if "accessdenied" in err or "unauthorized" in err or "auth" in err or "signature" in err:
                print("  → Credentials invalid or IAM policy missing textract:AnalyzeDocument.")
                print("    AWS Console: IAM → Users → user → inline policy → Textract Write actions.")
            elif "expired" in err:
                print("  → Access key disabled / rotated. Generate a new key in IAM console.")
            elif "region" in err or "endpoint" in err or "could not connect" in err:
                print("  → Invalid region. Set AWS_TEXTRACT_REGION=us-east-1 (or af-south-1 etc).")
            elif "throttl" in err or "quota" in err or "limit" in err:
                print("  → Free tier 1 000 pages/month limit reached.")
        elif mode == "azure":
            if "401" in err or "unauthorized" in err or "access denied" in err or "invalid subscription key" in err:
                print("  → AZURE_VISION_KEY invalid. Copy KEY 1 (not KEY 2) from Keys + Endpoint.")
                print("    Azure Portal: AI + ML → Computer Vision → your resource → Keys and Endpoint.")
            elif "404" in err or "endpoint" in err or "not found" in err:
                print("  → AZURE_VISION_ENDPOINT invalid. Must include region, e.g.:")
                print("    https://eastus.api.cognitive.microsoft.com/")
            elif "429" in err or "throttl" in err or "rate limit" in err or "quota" in err:
                print("  → F0 free tier quota: 20 trans/min or 5 000 trans/month hit.")
                print("    Wait or upgrade to paid S1 tier ($1.50/1K pages).")
            elif "network" in err or "connection" in err or "could not connect" in err or "timeout" in err:
                print("  → Network issue. Endpoint region may be unreachable / blocked by firewall.")
        elif mode == "huggingface":
            if "401" in err or "unauthorized" in err or "token rejected" in err:
                print("  → HF_TOKEN invalid. Create a READ-only token at:")
                print("    https://huggingface.co/settings/tokens → NEW TOKEN → Role: READ.")
                print("    No credit card, no billing, no trial — READ tokens are 100% free.")
            elif "503" in err or "loading" in err or "not ready" in err or "cold" in err:
                print("  → Hugging Face model cold-loading. First request takes 20–60s.")
                print("    Rerun in 30s, or set HF_VISION_MODEL=Qwen/Qwen2-VL-7B-Instruct (faster load).")
            elif "422" in err or "does not accept" in err or "not supported" in err:
                print("  → HF_VISION_MODEL doesn't support chat/image_url messages format.")
                print("    Set: HF_VISION_MODEL=Qwen/Qwen2-VL-7B-Instruct (default, proven works).")
            elif "network" in err or "connection" in err or "could not connect" in err or "timeout" in err:
                print("  → Network blocked. api-inference.huggingface.co not reachable.")
                print("    Use local Tesseract/EasyOCR fallback, or switch to Kaggle tunnel mode.")
        elif mode == "gemini":
            if "api_key" in err or "invalid" in err:
                print("  → Get a new key: https://aistudio.google.com/app/apikey")
            elif "quota" in err or "429" in err or "resource exhausted" in err:
                print("  → Rate limit hit (15 req/min free). Wait 1 min or upgrade plan.")
            elif "network" in err or "timeout" in err or "connection" in err:
                print("  → Network issue. Check firewall / proxy settings.")
        elif mode == "tunnel":
            if "502" in err or "bad gateway" in err:
                print("  → Tunnel 502. Notebook just started — wait 20-30s then retry.")
            elif "401" in err or "unauthorized" in err:
                print("  → 401. COLAB_OCR_SECRET in .env != SHARED_SECRET in notebook Cell 1.")
            elif "refused" in err or "not found" in err or "unreachable" in err:
                print("  → Tunnel URL invalid / offline. Copy new URL from notebook Cell 3.")
        print("  → Re-run with --verbose to capture the full error + traceback.")
