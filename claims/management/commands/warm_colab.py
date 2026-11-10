"""
Django management command: warm_colab
─────────────────────────────────────
Verifies that the currently configured OCR backend is reachable.

SIX modes are supported (auto-detected from .env — top wins if multiple set):

  1. REMOTE TUNNEL      → COLAB_OCR_URL set
     Hits GET /health first, then optionally spin-waits for readiness
     (handles 502 grace periods after notebook restart).

  2. AWS TEXTRACT       → AWS_ACCESS_KEY_ID + AWS_SECRET_ACCESS_KEY set
                            AND AWS_TEXTRACT_ENABLED not false.
     FOREVER FREE TIER: 1 000 pages/month.
     Calls textract.detect_document_text with a tiny JPEG to confirm
     credentials + region + permission to call the service.

  3. AZURE AI VISION    → AZURE_VISION_ENABLED=true + KEY + ENDPOINT set.
     FREE TIER F0: 20 trans/min · 5 000 trans/month.
     POSTs a 1×1 JPEG to /computervision/readanalyze, polls status until
     succeeded to validate: key, endpoint, network, no 429 throttling.

  4. HUGGING FACE (NO CC) → HF_TOKEN set (free READ-only HF account token).
     FOREVER FREE: 100 000 tokens / month permanent.
     Calls GET /api/whoami-v2 + optionally POST /models/<model> probe to
     verify: token is READ token, configured model exists, not cold-loading.

  5. DIRECT GEMINI API  → GEMINI_API_KEY set
     No warm-up required (Google's managed infra). Calls the REST
     models list endpoint to confirm the key is valid.

  6. LOCAL FALLBACK     → none configured.
     Prints a helpful message listing all 5 possible setups.

Old flags (--retries / --timeout / --retry-base) are accepted for
backwards compatibility and applied to the tunnel spin-wait when used.
"""

import sys
import time
from django.core.management.base import BaseCommand


_MODE_LABELS = {
    'tunnel':      'Remote Tunnel (Colab / Kaggle / VPS)',
    'textract':    'AWS Textract AnalyzeDocument (FORMS + TABLES)',
    'azure':       'Azure AI Vision Read API (F0 / S1 tier)',
    'huggingface': 'Hugging Face Serverless Inference (NO CREDIT CARD)',
    'gemini':      'Direct Gemini API',
    '':            'Not configured',
}


class Command(BaseCommand):
    help = (
        "Verify the active OCR backend (Textract / Azure / Hugging Face / "
        "Gemini / tunnel) is reachable and ready."
    )

    def add_arguments(self, parser):
        parser.add_argument("--retries",    type=int, default=6,
                            help="(tunnel mode) max /health poll attempts")
        parser.add_argument("--timeout",    type=int, default=200,
                            help="(ignored, kept for backwards compat)")
        parser.add_argument("--retry-base", type=int, default=8,
                            help="(tunnel mode) seconds between /health polls")

    def handle(self, *args, **options):
        from claims.colab_ocr_client import (
            health_check, is_configured, _active_mode,
            _get_tunnel_url, _get_api_key, _get_model,
            _get_aws_keys, _get_azure_keys, _get_hf_keys,
        )

        mode = _active_mode()

        self.stdout.write("")
        self.stdout.write("=" * 65)
        self.stdout.write("  OCR Backend — " + _MODE_LABELS.get(mode, _MODE_LABELS['']))
        self.stdout.write("=" * 65)
        self.stdout.write("")

        if not is_configured():
            self.stderr.write(
                "  ⚠️   No OCR backend configured. OCR will fall back to\n"
                "     local Tesseract / EasyOCR (slower, worse accuracy on licences).\n\n"
                "     Choose ONE of the following in your .env file:\n\n"
                "     ① AWS Textract (RECOMMENDED — best for forms/licences)\n"
                "         AWS_TEXTRACT_ENABLED=true\n"
                "         AWS_ACCESS_KEY_ID=…\n"
                "         AWS_SECRET_ACCESS_KEY=…\n"
                "         # optional region override: AWS_TEXTRACT_REGION=us-east-1\n"
                "         FREE TIER: 1 000 pages/month forever\n\n"
                "     ② Azure AI Vision Read API (excellent print accuracy)\n"
                "         AZURE_VISION_ENABLED=true\n"
                "         AZURE_VISION_KEY=…\n"
                "         AZURE_VISION_ENDPOINT=https://YOUR-REGION.api.cognitive.microsoft.com/\n"
                "         FREE TIER F0: 20 trans/min · 5 000 trans/month\n\n"
                "     ③ Hugging Face (NO CREDIT CARD required — permanent free tier)\n"
                "         HF_TOKEN=hf_…\n"
                "         (FREE READ-only token from: https://huggingface.co/settings/tokens)\n"
                "         100 000 tokens / month forever. Default model: Qwen/Qwen2-VL-7B-Instruct.\n"
                "         Optional HF_VISION_MODEL=Qwen/Qwen2-VL-72B-Instruct for better accuracy.\n\n"
                "     ④ Direct Gemini API (simplest — no tunnel)\n"
                "         GEMINI_API_KEY=…\n"
                "         (free at https://aistudio.google.com/app/apikey)\n\n"
                "     ⑤ Remote tunnel (Colab/Kaggle notebook)\n"
                "         COLAB_OCR_URL=https://…\n"
                "         COLAB_OCR_SECRET=…\n"
            )
            sys.exit(0)

        # ── Hugging Face Inference mode (NO CREDIT CARD) ────────────────
        if mode == "huggingface":
            hf_token, hf_model = _get_hf_keys()
            self.stdout.write(
                "  Using HUGGING FACE Serverless Inference API.\n"
                "  NO CREDIT CARD REQUIRED. FREE permanent tier:\n"
                "  100 000 tokens / month via a READ-only HF account token.\n"
            )
            masked_key = (
                (hf_token[:8] + "…" + "*" * 8) if hf_token else "<missing>"
            )
            self.stdout.write(f"  HF token     : {masked_key}")
            self.stdout.write(f"  Vision model : {hf_model}")
            self.stdout.write("  Running whoami-v2 auth probe + inference endpoint probe …\n")

            hc = health_check()
            if hc["ok"]:
                sr = hc.get("server_response") or {}
                self.stdout.write(self.style.SUCCESS(
                    "  ✅  Hugging Face reachable + token valid."))
                if sr.get("hf_user"):
                    self.stdout.write(f"     HF user          : {sr['hf_user']}")
                if sr.get("configured_model"):
                    self.stdout.write(f"     Configured model : {sr['configured_model']}")
                if sr.get("auth"):
                    self.stdout.write(f"     Auth method      : {sr['auth']}")
                if sr.get("inference_status"):
                    self.stdout.write(
                        f"     Inference probe  : HTTP {sr['inference_status']}")
                self.stdout.write(self.style.SUCCESS(
                    "🎉  Ready. OCR calls will use Hugging Face Serverless Inference."))
            else:
                self.stderr.write(self.style.ERROR(
                    "  ❌  Hugging Face health check FAILED"))
                self.stderr.write(f"     error: {hc.get('error')}")
                self._hint_for_huggingface_failure(hc)
                sys.exit(2)
            self.stdout.write("")
            return

        # ── Direct Gemini API mode ──────────────────────────────────────
        if mode == "gemini":
            self.stdout.write(
                "  Using the DIRECT GEMINI API integration — no notebook,\n"
                "  no tunnel, no cold-start wait. Each OCR call goes straight\n"
                "  to Google's API and typically completes in 1–5 seconds.\n"
            )
            self.stdout.write(f"  Active model : {_get_model()}")
            self.stdout.write("  Running REST API health check …\n")

            hc = health_check()
            if hc["ok"]:
                models = (hc.get("server_response") or {}).get("available_models", [])
                self.stdout.write(self.style.SUCCESS(
                    "  ✅  Gemini API reachable + key valid."))
                if models:
                    self.stdout.write(
                        f"     Available vision models (first 5): {', '.join(models)}")
                self.stdout.write("")
                self.stdout.write(self.style.SUCCESS(
                    "🎉  Ready. OCR calls will use the Direct Gemini API."))
            else:
                self.stderr.write(self.style.ERROR(
                    "  ❌  Gemini API health check FAILED"))
                self.stderr.write(f"     error: {hc.get('error')}")
                self._hint_for_gemini_failure(hc)
                sys.exit(1)
            self.stdout.write("")
            return

        # ── Azure Vision mode ───────────────────────────────────────────
        if mode == "azure":
            azure_key, azure_endpoint = _get_azure_keys()
            self.stdout.write(
                "  Using AZURE AI VISION Read API.\n"
                "  Excellent print-text accuracy with global Azure regions.\n"
                "  FREE TIER F0: 20 trans/min · 5 000 trans/month.\n"
            )
            masked_key = (
                (azure_key[:8] + "…" + "*" * 8) if azure_key else "<missing>"
            )
            self.stdout.write(f"  Endpoint     : {azure_endpoint}")
            self.stdout.write(f"  Key (masked) : {masked_key}")
            self.stdout.write("  Running readanalyze 2-step connectivity test …\n")

            hc = health_check()
            if hc["ok"]:
                sr = hc.get("server_response") or {}
                self.stdout.write(self.style.SUCCESS(
                    "  ✅  Azure Vision reachable + key valid."))
                self.stdout.write(f"     Submit HTTP status: {sr.get('submit_status')}")
                self.stdout.write(f"     Final Read status  : {sr.get('final_status')}")
                self.stdout.write(f"     Lines extracted    : {sr.get('lines_count')}")
                if sr.get("endpoint"):
                    self.stdout.write(f"     Endpoint           : {sr['endpoint']}")
                self.stdout.write(self.style.SUCCESS(
                    "🎉  Ready. OCR calls will use Azure AI Vision Read API."))
            else:
                self.stderr.write(self.style.ERROR(
                    "  ❌  Azure Vision health check FAILED"))
                self.stderr.write(f"     error: {hc.get('error')}")
                self._hint_for_azure_failure(hc)
                sys.exit(2)
            self.stdout.write("")
            return

        # ── AWS Textract mode ───────────────────────────────────────────
        if mode == "textract":
            key_id, secret, region = _get_aws_keys()
            self.stdout.write(
                "  Using AWS Textract ANALYZE DOCUMENT (FORMS + TABLES).\n"
                "  Best accuracy for structured SADC/RTSA licence forms.\n"
                "  FREE TIER: 1 000 pages/month per account.\n"
            )
            masked_key = (
                (key_id[:8] + "…" + "*" * 8) if key_id else "<missing>"
            )
            self.stdout.write(f"  Region       : {region}")
            self.stdout.write(f"  Access key   : {masked_key}")
            self.stdout.write("  Running detect_document_text connectivity test …\n")

            hc = health_check()
            if hc["ok"]:
                sr = hc.get("server_response") or {}
                self.stdout.write(self.style.SUCCESS(
                    "  ✅  AWS Textract reachable + credentials valid."))
                if sr.get("endpoint"):
                    self.stdout.write(f"     Endpoint       : {sr['endpoint']}")
                if sr.get("region"):
                    self.stdout.write(f"     Effective region: {sr['region']}")
                self.stdout.write(
                    f"     Detect-document-text returned {sr.get('detect_blocks_count', '?')} blocks\n")
                self.stdout.write(self.style.SUCCESS(
                    "🎉  Ready. OCR calls will use AWS Textract AnalyzeDocument."))
            else:
                self.stderr.write(self.style.ERROR(
                    "  ❌  AWS Textract health check FAILED"))
                self.stderr.write(f"     error: {hc.get('error')}")
                self._hint_for_textract_failure(hc)
                sys.exit(2)
            self.stdout.write("")
            return

        # ── Remote tunnel mode ──────────────────────────────────────────
        url = _get_tunnel_url()
        retries    = max(1, int(options.get("retries") or 6))
        poll_secs  = max(2, int(options.get("retry-base") or 8))

        self.stdout.write(f"  Tunnel URL   : {url}")
        self.stdout.write(f"  Poll retries : {retries}  (every {poll_secs}s)\n")
        self.stdout.write(
            "  Polling GET /health until the tunnel reports ready.\n"
            "  (If you just restarted the notebook, expect 502/connection-refused\n"
            "   for the first 20–40 seconds — that's expected.)\n"
        )

        last_error = None
        for attempt in range(1, retries + 1):
            hc = health_check()
            if hc["ok"]:
                info = hc.get("server_response") or {}
                self.stdout.write(self.style.SUCCESS(
                    f"  ✅  Attempt {attempt}: /health OK"))
                for key in ("model", "server", "tunnel", "date"):
                    if key in info:
                        self.stdout.write(f"     {key:12s}: {info[key]}")
                self.stdout.write("")
                self.stdout.write(self.style.SUCCESS(
                    "🎉  Ready. OCR calls will route through the remote tunnel."))
                self.stdout.write(
                    f"     Result source tagged as ocr_source='colab_tunnel'.")
                self.stdout.write("")
                return
            last_error = hc.get("error") or "unknown error"
            self.stdout.write(
                f"  ⏳  Attempt {attempt}/{retries}: not ready yet — {last_error}")
            if attempt < retries:
                time.sleep(poll_secs)

        self.stderr.write(self.style.ERROR(
            f"  ❌  Tunnel still not ready after {retries} attempts."))
        self.stderr.write(f"     last error: {last_error}")
        self.stderr.write("")
        self.stderr.write(
            "  Troubleshooting:\n"
            "  1. Keep the Kaggle/Colab browser tab open and confirm Cell 3 ran.\n"
            "  2. Re-copy COLAB_OCR_URL from Cell 3 output — URLs change on restart.\n"
            "  3. Confirm COLAB_OCR_SECRET matches SHARED_SECRET in Cell 1.\n"
            "  4. Run Cell 4 (Test connection) in the notebook.\n"
            "  5. Run `python manage.py check_colab_connection` for deep diagnostics."
        )
        sys.exit(3)

    # ── Hint helpers ────────────────────────────────────────────────────────

    @staticmethod
    def _hint_for_gemini_failure(hc: dict):
        err = (hc.get("error") or "").lower()
        if "api_key" in err or "invalid" in err or "api key" in err:
            print("  → Gemini API key is invalid or revoked.")
            print("    Get a new key at: https://aistudio.google.com/app/apikey")
            print("    Then update GEMINI_API_KEY in your .env file.")
        elif "quota" in err or "429" in err or "resource exhausted" in err:
            print("  → Free tier rate limit hit.")
            print("    Wait a minute and retry, or enable billing at:")
            print("    https://ai.google.dev/pricing")
        elif "network" in err or "connection" in err or "timeout" in err:
            print("  → Network issue reaching Gemini. Check your internet/firewall.")
        else:
            print("  → Run with: python manage.py check_colab_connection --verbose")

    @staticmethod
    def _hint_for_textract_failure(hc: dict):
        err = (hc.get("error") or "").lower()
        if "accessdenied" in err or "unauthorized" in err or "auth" in err or "signature" in err:
            print("  → Credentials invalid or IAM policy missing textract:AnalyzeDocument.")
            print("    Fix steps in AWS Console:")
            print("    1. IAM → Users → select the access key's user → Add permissions →")
            print("       Create inline policy → Service: Textract → Write → AnalyzeDocument →")
            print("       DetectDocumentText (Read is optional). Save changes.")
            print("    2. Confirm the access key / secret are not pasted with trailing spaces.")
            print("    3. If using S3 too: reuse the same keys you already configured for storage.")
        elif "expired" in err or "expire" in err:
            print("  → The AWS access key has been disabled, rotated, or expired.")
            print("    Generate a new key in IAM → Users → Security credentials → Access keys.")
        elif "region" in err or "endpoint" in err or "could not connect" in err:
            print("  → Network / region issue.")
            print("    Double-check AWS_TEXTRACT_REGION (or AWS_S3_REGION_NAME) is a valid")
            print("    Textract region (e.g. us-east-1, eu-west-1, af-south-1).")
        elif "throttl" in err or "limit" in err or "rate" in err or "quota" in err:
            print("  → Textract throttled / free-tier limit hit.")
            print("    Free tier is 1 000 pages/month — monitor usage in AWS Billing.")
        else:
            print("  → For a full Textract stacktrace + JSON request, run:")
            print("    python manage.py check_colab_connection --verbose")

    @staticmethod
    def _hint_for_azure_failure(hc: dict):
        err = (hc.get("error") or "").lower()
        if "401" in err or "unauthorized" in err or "access denied" in err or "invalid subscription key" in err:
            print("  → Azure key invalid. Double-check AZURE_VISION_KEY in .env.")
            print("    Find it in Portal: AI + Machine Learning → Computer Vision →")
            print("    your resource → Keys and Endpoint → KEY 1.")
        elif "404" in err or "endpoint" in err or "not found" in err:
            print("  → AZURE_VISION_ENDPOINT is wrong or the resource was deleted.")
            print("    Paste the full endpoint exactly from Keys and Endpoint.")
            print("    e.g. https://eastus.api.cognitive.microsoft.com/")
        elif "429" in err or "throttl" in err or "rate limit" in err or "quota" in err:
            print("  → F0 free tier quota hit (5 000 trans/month OR 20/min).")
            print("    Wait a minute. If hitting 429 often, upgrade the tier to S1.")
        elif "network" in err or "connection" in err or "could not connect" in err or "timeout" in err:
            print("  → Network issue. Confirm the region in your endpoint is reachable.")
        else:
            print("  → For full Azure error details run: python manage.py check_colab_connection --verbose")

    @staticmethod
    def _hint_for_huggingface_failure(hc: dict):
        err = (hc.get("error") or "").lower()
        if "401" in err or "unauthorized" in err or "token rejected" in err:
            print("  → Hugging Face token invalid or revoked.")
            print("    Go to https://huggingface.co/settings/tokens")
            print("    → Create new token → Name: insurance-ocr → Role: READ → Create")
            print("    Copy the new token and set HF_TOKEN=hf_… in your .env.")
            print("    (You MUST create the token from a logged-in HF account.")
            print("     No credit card, no billing, no trial — READ tokens are 100% free.)")
        elif "503" in err or "loading" in err or "not ready" in err or "cold" in err:
            print("  → Hugging Face model is being cold-loaded into serverless GPU.")
            print("    First request per model takes 20–60s. Rerun in 30s, or")
            print("    switch HF_VISION_MODEL=Qwen/Qwen2-VL-7B-Instruct (smaller, loads faster).")
        elif "422" in err or "does not accept" in err or "not supported" in err:
            print("  → Configured HF_VISION_MODEL does not accept the chat messages format.")
            print("    Fix: set HF_VISION_MODEL=Qwen/Qwen2-VL-7B-Instruct (already default).")
            print("    Or try: HF_VISION_MODEL=Qwen/Qwen2-VL-72B-Instruct")
            print("    (Only newer vision-language models support the chat/image_url protocol.)")
        elif "network" in err or "connection" in err or "timeout" in err:
            print("  → Network issue reaching api-inference.huggingface.co.")
            print("    Check firewall / DNS. If blocked, use text-only local fallback")
            print("    or the Kaggle notebook tunnel mode.")
        else:
            print("  → For full Hugging Face error details run:")
            print("    python manage.py check_colab_connection --verbose")
