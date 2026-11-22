"""
colab_ocr_client.py
───────────────────
Multi-mode OCR client for driver's licence expiry detection.

SIX modes are supported. Priority (top wins if multiple are configured):

  1. REMOTE TUNNEL      → COLAB_OCR_URL set (Colab / Kaggle / VPS Flask server)
       Image POSTed as multipart/form-data to the remote Flask server which
       runs the OCR server-side. Good for isolating SDK + credentials.
       Returns JSON with same contract as direct modes.

  2. AWS TEXTRACT       → AWS_ACCESS_KEY_ID + AWS_SECRET_ACCESS_KEY set AND
                          AWS_TEXTRACT_ENABLED is not false/"0"/"".
       Uses AWS Textract AnalyzeDocument with FORMS + TABLES features.
       Reuses the same AWS credentials already used by S3 media storage.
       FOREVER FREE TIER: 1 000 pages/month per account.
       Best accuracy for structured licence forms (key-value pairs).

  3. AZURE AI VISION    → AZURE_VISION_ENABLED=true + AZURE_VISION_KEY +
                          AZURE_VISION_ENDPOINT set.
       Calls Azure's public Read API directly via the `requests` lib we ship
       (no extra pip install).
       FREE TIER F0: 20 trans/min · 5 000 trans/month (S1 paid is ~$1.50/1K).
       Best global data residency (50+ Azure regions) + great print accuracy.

  4. HUGGING FACE (NO CC) → HF_TOKEN set (free READ-only token, no credit card).
       Calls Hugging Face Serverless Inference API directly via `requests`.
       FOREVER FREE: 100 000 tokens / month permanent.
       Default model: Qwen/Qwen2-VL-7B-Instruct (good OCR for dates).
       No credit card, no billing, no trial period — just a free HF account.

  5. DIRECT GEMINI API  → GEMINI_API_KEY set (no notebook, no tunnel).
       Each call hits Google's Gemini API directly.
       Free tier: 15 req/min · 1 500 req/day.

  6. LOCAL FALLBACK     → None of the above configured.
       call_colab_ocr returns None. The caller (ocr_utils) falls back to
       local Tesseract + EasyOCR as documented.

Shared return format (mirrors ocr_utils.validate_license_expiry contract):
    {
        'is_valid':       bool,
        'status':         'passed' | 'failed' | 'inconclusive',
        'message':        str,
        'keywords_found': list,
        'expiry_date':    datetime.date | None,
        'found_dates':    list[str],   # ISO strings
        'ocr_source':     'colab_tunnel' | 'aws_textract' | 'azure_vision'
                            | 'huggingface' | 'gemini',
    }
"""

import base64
import datetime
import json
import logging
import os
import re
import socket
import time as _time_mod
import uuid

logger = logging.getLogger(__name__)

# ═══════════════════════════════════════════════════════════════════════════════
# DNS / network liveness helpers
# ═══════════════════════════════════════════════════════════════════════════════

_DNS_DEAD_CACHE_TTL_S = 90
_dns_dead_cache = {'dead': False, 'until': 0.0}
# Per-hostname DNS cache — handles selective DNS blocking (e.g. only
# api-inference.huggingface.co is blocked, but 1.1.1.1 resolves fine).
_host_dns_cache: dict[str, tuple[bool, float]] = {}

# Overall wall-clock budget for the entire cloud-OCR phase.  If all
# configured cloud backends haven't produced a conclusive result within
# this many seconds, we bail out and let the caller fall back to local
# Tesseract/EasyOCR.  This prevents a slow Gemini 429 + a slow
# HuggingFace DNS-failure retry loop from hanging the page for 30s+.
_CLOUD_OCR_OVERALL_TIMEOUT_S = 15.0

# "All cloud backends just failed" cache.  When every configured cloud
# backend returns None, we remember that for this many seconds so the
# next licence image (or the next page load) skips straight to local
# OCR instead of re-probing every dead backend again.
# Set to 5 seconds — short enough that each licence image on the same
# claim gets a fresh OCR.space attempt rather than being skipped for
# a full minute after one failure.
_CLOUD_OCR_ALL_FAILED_TTL_S = 5.0
_cloud_ocr_all_failed_until: float = 0.0


def _is_dns_dead(target_host: str | None = None) -> bool:
    """Cheap, cached DNS liveness probe.

    With no argument: probes a well-known public host (one.one.one.one)
    to detect fully-broken system DNS.

    With `target_host`: also resolves a specific hostname. Handles the
    common corporate-network scenario where only selected hostnames
    (e.g. api-inference.huggingface.co, generativelanguage.googleapis.com)
    are DNS-blocked while general internet works.

    Result is cached for _DNS_DEAD_CACHE_TTL_S seconds so we don't
    hammer the resolver every page load.
    """
    now = _time_mod.time()
    general_dead = False
    # 1. General liveness probe
    if now < _dns_dead_cache['until']:
        general_dead = _dns_dead_cache['dead']
    else:
        try:
            socket.getaddrinfo('one.one.one.one', 443, family=socket.AF_UNSPEC,
                               type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP,
                               timeout=2)
            general_dead = False
        except (socket.gaierror, OSError, TimeoutError):
            general_dead = True
        except Exception:
            general_dead = False
        _dns_dead_cache['dead'] = general_dead
        _dns_dead_cache['until'] = now + _DNS_DEAD_CACHE_TTL_S
        if general_dead:
            logger.warning(
                '[ocr_client] General DNS probe failed — skipping all cloud OCR '
                'backends for the next %ds. Local EasyOCR + Tesseract used instead.',
                _DNS_DEAD_CACHE_TTL_S)
    if general_dead:
        return True

    # 2. Optional: specific-target DNS probe.
    if not target_host:
        return False
    host_key = target_host.lower().strip()
    if not host_key:
        return False
    cached = _host_dns_cache.get(host_key)
    if cached is not None and cached[1] > now:
        return cached[0]
    target_dead = True
    try:
        socket.getaddrinfo(host_key, 443, family=socket.AF_UNSPEC,
                           type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP,
                           timeout=2)
        target_dead = False
    except (socket.gaierror, OSError, TimeoutError):
        target_dead = True
    except Exception:
        target_dead = False
    _host_dns_cache[host_key] = (target_dead, now + _DNS_DEAD_CACHE_TTL_S)
    if target_dead:
        logger.warning(
            '[ocr_client] DNS for %r failed — skipping cloud backend for next %ds. '
            'Local EasyOCR + Tesseract will be used.', host_key,
            _DNS_DEAD_CACHE_TTL_S)
    return target_dead


def _mark_host_dns_dead(host: str) -> None:
    """Mark a specific hostname as DNS-dead in the per-host cache.

    Called when an actual HTTP request fails with a DNS resolution error
    (the pre-check may have passed because of a stale resolver cache, but
    the real connection failed).  This makes subsequent calls skip the
    backend immediately instead of re-attempting and waiting for the
    DNS lookup to fail again.
    """
    host_key = (host or '').lower().strip()
    if not host_key:
        return
    now = _time_mod.time()
    _host_dns_cache[host_key] = (True, now + _DNS_DEAD_CACHE_TTL_S)
    logger.warning(
        '[ocr_client] Marking %r as DNS-dead for %ds (post-request DNS '
        'failure).', host_key, _DNS_DEAD_CACHE_TTL_S)


def _dns_target_for_mode(mode: str) -> str | None:
    """Return the specific external hostname this mode would call, so we
    can pre-check its DNS resolution and detect selective DNS blocks."""
    if mode == 'huggingface':
        return 'router.huggingface.co'
    if mode == 'ocrspace':
        return 'api.ocr.space'
    if mode == 'gemini':
        return 'generativelanguage.googleapis.com'
    if mode == 'azure':
        _, ep = _get_azure_keys()
        if ep:
            try:
                from urllib.parse import urlparse
                return urlparse(ep).hostname
            except Exception:
                return None
        return None
    if mode == 'textract':
        _, _, region = _get_aws_keys()
        return f'textract.{region or "us-east-1"}.amazonaws.com'
    if mode == 'tunnel':
        url = _get_tunnel_url()
        if url:
            try:
                from urllib.parse import urlparse
                return urlparse(url).hostname
            except Exception:
                return None
        return None
    return None


def _is_dns_error(exc: Exception) -> bool:
    """Return True if an exception is caused by a DNS resolution failure.

    Matching these lets every HTTP backend abort its retry loop immediately
    (no point retrying DNS failures for 25+ seconds).
    """
    msg = f'{type(exc).__name__}: {exc}'
    markers = (
        'NameResolutionError',
        'Name or service not known',
        'gaierror',
        'getaddrinfo failed',
        'nodename nor servname provided',
        'Temporary failure in name resolution',
        'DNS_PROBE_FINISHED_NXDOMAIN',
    )
    if any(m in msg for m in markers):
        return True
    # Also unwrap chained urllib3 / requests exceptions
    cause = exc
    while cause is not None:
        if isinstance(cause, socket.gaierror):
            return True
        cause = getattr(cause, '__cause__', None) or getattr(cause, 'reason', None)
    return False

DEFAULT_MODEL = 'gemini-2.5-flash-lite'
DEFAULT_HF_MODEL = 'Qwen/Qwen2.5-VL-3B-Instruct'

_SYSTEM_PROMPT = """You are an OCR assistant specialising in driver's licence documents.
Examine the provided image and extract the licence expiry / validity date.

Reply with ONLY a JSON object — no markdown fences, no extra text — in this exact shape:
{
  "status":      "passed" | "failed" | "inconclusive",
  "expiry_date": "YYYY-MM-DD" or null,
  "message":     "brief human-readable explanation",
  "found_dates": ["YYYY-MM-DD", ...],
  "keywords_found": ["expiry", ...]
}

Rules:
- "passed"       → licence is present and not yet expired
- "failed"       → licence is present and has expired
- "inconclusive" → image is unreadable, no date found, or it is not a licence
- expiry_date    → the most likely expiry/validity date in ISO-8601 format, or null
- found_dates    → every date you can read in the image (ISO-8601), may be empty
- keywords_found → expiry-related label words you spotted (e.g. "expiry", "valid until")
- Do NOT include any text outside the JSON object."""


# ═══════════════════════════════════════════════════════════════════════════════
# Configuration helpers
# ═══════════════════════════════════════════════════════════════════════════════

def _get_api_key() -> str:
    return os.environ.get('GEMINI_API_KEY', '').strip()


def _get_model() -> str:
    return os.environ.get('GEMINI_MODEL', DEFAULT_MODEL).strip() or DEFAULT_MODEL


def _get_tunnel_url() -> str:
    return os.environ.get('COLAB_OCR_URL', '').strip().rstrip('/')


def _get_tunnel_secret() -> str:
    return os.environ.get('COLAB_OCR_SECRET', '').strip()


def _get_azure_keys():
    """Return (key, endpoint) if Azure is configured, else (None, None)."""
    enabled_raw = os.environ.get('AZURE_VISION_ENABLED', '').strip().lower()
    if enabled_raw in ('0', 'false', 'no', 'off', ''):
        return None, None
    key = os.environ.get('AZURE_VISION_KEY', '').strip()
    endpoint = os.environ.get('AZURE_VISION_ENDPOINT', '').strip().rstrip('/')
    if not key or not endpoint:
        return None, None
    return key, endpoint


def _get_aws_keys():
    """Return (key_id, secret_key, region) or (None, None, None) if Textract
    is not configured / explicitly disabled."""
    enabled_raw = os.environ.get('AWS_TEXTRACT_ENABLED', '').strip().lower()
    if enabled_raw in ('0', 'false', 'no', 'off', ''):
        return None, None, None
    key_id = os.environ.get('AWS_ACCESS_KEY_ID', '').strip()
    secret = os.environ.get('AWS_SECRET_ACCESS_KEY', '').strip()
    if not key_id or not secret:
        return None, None, None
    region = (
        os.environ.get('AWS_TEXTRACT_REGION', '').strip()
        or os.environ.get('AWS_S3_REGION_NAME', '').strip()
        or os.environ.get('AWS_REGION', '').strip()
        or 'us-east-1'
    )
    return key_id, secret, region


def _get_hf_keys():
    """Return (hf_token, hf_model) or (None, None) if Hugging Face
    Inference API is not configured.

    No credit card required. Get a free READ-only token at:
        https://huggingface.co/settings/tokens
    Free tier: 100 000 tokens / month permanent (no trial, no billing).
    """
    token = os.environ.get('HF_TOKEN', '').strip()
    if not token:
        # Also accept HUGGING_FACE_HUB_TOKEN (alternate env var name)
        token = os.environ.get('HUGGING_FACE_HUB_TOKEN', '').strip()
    if not token:
        return None, None
    model = (
        os.environ.get('HF_VISION_MODEL', '').strip()
        or os.environ.get('HF_MODEL', '').strip()
        or DEFAULT_HF_MODEL
    )
    return token, model


def _get_ocrspace_key() -> str | None:
    """Return the OCR.space API key or None if not configured.
    Free tier: 25,000 requests/month, no credit card required.
    Get a key at: https://ocr.space/ocrapi
    """
    # Try os.environ first, then fall back to python-decouple so the key
    # is found regardless of whether the .env file has been loaded into
    # the process environment yet.
    key = os.environ.get('OCRSPACE_API_KEY', '').strip()
    if not key:
        try:
            from decouple import config as _decouple_config
            key = _decouple_config('OCRSPACE_API_KEY', default='').strip()
        except Exception:
            pass
    return key if key else None


def _active_mode() -> str:
    """Return 'ocrspace' if configured, else ''.
    All other backends are disabled — OCR.space is the sole provider.
    """
    if _get_ocrspace_key():
        return 'ocrspace'
    return ''


def _all_configured_modes() -> list[str]:
    """Return configured cloud backends in priority order.
    Restricted to OCR.space only — all other backends are disabled.
    """
    modes = []
    if _get_ocrspace_key():
        modes.append('ocrspace')
    return modes


def is_configured() -> bool:
    return _active_mode() != ''


# ═══════════════════════════════════════════════════════════════════════════════
# Public API
# ═══════════════════════════════════════════════════════════════════════════════

def health_check() -> dict:
    """
    Verify the currently active OCR backend is reachable.

    Always returns a dict (never None, never raises):
        {
            'ok':              bool,
            'mode':            'tunnel' | 'textract' | 'azure'
                                 | 'huggingface' | 'gemini' | '',
            'tunnel_url':      str,
            'textract_region': str | None,
            'azure_endpoint':  str | None,
            'hf_model':        str | None,
            'api_key_set':     bool,
            'model':           str,
            'error':           str | None,
            'server_response': dict | None,
        }
    """
    mode = _active_mode()
    azure_key, azure_ep = _get_azure_keys()
    hf_token, hf_model = _get_hf_keys()
    result = {
        'ok':              False,
        'mode':            mode,
        'tunnel_url':      _get_tunnel_url(),
        'textract_region': _get_aws_keys()[2] if mode == 'textract' else None,
        'azure_endpoint':  azure_ep if mode == 'azure' else None,
        'hf_model':        hf_model if mode == 'huggingface' else None,
        'api_key_set':     bool(_get_api_key()),
        'model':           _get_model(),
        'error':           None,
        'server_response': None,
    }

    if not mode:
        result['error'] = (
            'No OCR backend configured. Set one of the following in .env:\n'
            '  · AWS_ACCESS_KEY_ID + AWS_SECRET_ACCESS_KEY + AWS_TEXTRACT_ENABLED=true\n'
            '  · AZURE_VISION_KEY + AZURE_VISION_ENDPOINT + AZURE_VISION_ENABLED=true\n'
            '  · HF_TOKEN (Hugging Face — NO CREDIT CARD needed; 100k tokens/mo free)\n'
            '  · GEMINI_API_KEY\n'
            '  · COLAB_OCR_URL (optionally with COLAB_OCR_SECRET)\n'
            'Otherwise OCR falls back to local Tesseract/EasyOCR.'
        )
        logger.warning('[ocr_client] health_check: %s', result['error'])
        return result

    if mode == 'tunnel':
        return _health_check_tunnel(result)
    if mode == 'textract':
        return _health_check_textract(result)
    if mode == 'azure':
        return _health_check_azure(result)
    if mode == 'huggingface':
        return _health_check_huggingface(result)
    return _health_check_direct(result)


def call_colab_ocr(image_file) -> dict | None:
    """
    Dispatch to cloud OCR backends, trying each configured one in priority
    order until one succeeds.

    Priority: tunnel > textract > azure > gemini > huggingface.
    If the top backend fails (rate-limit, DNS, transient error), the next
    configured backend is tried automatically before falling back to local
    OCR. This means a Gemini 429 will transparently use Hugging Face.

    Two speed safeguards keep this from hanging the page:
      * An overall wall-clock timeout (_CLOUD_OCR_OVERALL_TIMEOUT_S). If
        all backends together take longer than that, we bail out.
      * An "all backends just failed" cache
        (_CLOUD_OCR_ALL_FAILED_TTL_S). If every configured backend failed
        on the previous call, we skip straight to None for the next TTL
        window so the caller falls back to local OCR immediately.

    Takes image_file (Django FieldFile, file-like, or path str/Path).
    Returns a parsed result dict matching the standard contract, or None
    on any failure (in which case the caller falls back to local OCR).
    """
    global _cloud_ocr_all_failed_until

    modes = _all_configured_modes()
    if not modes:
        return None

    now = _time_mod.time()

    # Short-circuit: if every cloud backend failed within the last TTL
    # window, don't waste time re-probing them all again.  The caller
    # will fall straight through to local Tesseract/EasyOCR.
    if now < _cloud_ocr_all_failed_until:
        logger.info(
            '[ocr_client] all cloud backends failed recently — skipping '
            'cloud OCR and falling back to local OCR.')
        return None

    image_bytes = _read_image_bytes(image_file)
    if image_bytes is None or len(image_bytes) == 0:
        return None

    deadline = now + _CLOUD_OCR_OVERALL_TIMEOUT_S
    any_attempted = False

    for mode in modes:
        # Check the overall wall-clock budget before each backend.
        if _time_mod.time() >= deadline:
            logger.warning(
                '[ocr_client] cloud OCR overall timeout (%.1fs) reached after '
                'mode=%s — falling back to local OCR.',
                _CLOUD_OCR_OVERALL_TIMEOUT_S, mode)
            break

        target = _dns_target_for_mode(mode)
        if target and _is_dns_dead(target):
            logger.warning(
                '[ocr_client] DNS unreachable for mode=%s — skipping to next '
                'backend.', mode)
            continue

        any_attempted = True
        payload = None
        source_label = None
        if mode == 'tunnel':
            payload = _call_tunnel(image_bytes)
            source_label = 'colab_tunnel'
        elif mode == 'textract':
            payload = _call_aws_textract(image_bytes)
            source_label = 'aws_textract'
        elif mode == 'azure':
            payload = _call_azure_vision(image_bytes)
            source_label = 'azure_vision'
        elif mode == 'ocrspace':
            payload = _call_ocrspace(image_bytes)
            source_label = 'ocrspace'
        elif mode == 'huggingface':
            payload = _call_huggingface(image_bytes)
            source_label = 'huggingface'
        else:
            payload = _call_direct_gemini(image_bytes)
            source_label = 'gemini'

        if payload is None:
            logger.info(
                '[ocr_client] mode=%s returned no result — trying next '
                'configured backend.', mode)
            continue

        parsed = _parse_response(payload)
        if parsed is None:
            logger.info(
                '[ocr_client] mode=%s returned unparseable response — trying '
                'next configured backend.', mode)
            continue

        # Success — clear the "all failed" cache so future calls try cloud
        # OCR again normally.
        _cloud_ocr_all_failed_until = 0.0
        parsed['ocr_source'] = source_label
        return parsed

    # No backend succeeded.  If we actually attempted at least one backend
    # (i.e. not all were skipped by the DNS pre-check), remember that all
    # cloud backends failed so the next call skips straight to local OCR.
    if any_attempted:
        _cloud_ocr_all_failed_until = _time_mod.time() + _CLOUD_OCR_ALL_FAILED_TTL_S
        logger.warning(
            '[ocr_client] all %d configured cloud backends failed — local OCR '
            'fallback will run. Cloud OCR will be skipped for the next %ds.',
            len(modes), _CLOUD_OCR_ALL_FAILED_TTL_S)
    else:
        logger.warning(
            '[ocr_client] all %d configured cloud backends were skipped '
            '(DNS pre-check) — local OCR fallback will run.', len(modes))
    return None


# ═══════════════════════════════════════════════════════════════════════════════
# Mode 1: Remote tunnel (Colab / Kaggle / VPS)
# ═══════════════════════════════════════════════════════════════════════════════

TUNNEL_HTTP_TIMEOUT = 180
TUNNEL_502_GRACE_S = 20
TUNNEL_RETRIES = 2


def _health_check_tunnel(result: dict) -> dict:
    url = _get_tunnel_url()
    try:
        import urllib.request
        with urllib.request.urlopen(f'{url}/health', timeout=15) as r:
            info = json.loads(r.read().decode())
            result['ok'] = True
            result['server_response'] = info
            logger.info('[ocr_client][tunnel] health OK: %s', info)
    except Exception as exc:
        result['error'] = f'{type(exc).__name__}: {exc}'
        logger.warning('[ocr_client][tunnel] health failed: %s', result['error'])
    return result


def _call_tunnel(image_bytes: bytes) -> dict | None:
    import urllib.request
    import urllib.error

    url = _get_tunnel_url()
    secret = _get_tunnel_secret()
    last_error = None

    for attempt in range(1, TUNNEL_RETRIES + 2):
        boundary = b'----OCRBoundary' + uuid.uuid4().hex.encode()
        body = (
            b'--' + boundary + b'\r\n'
            b'Content-Disposition: form-data; name="secret"\r\n\r\n'
            + secret.encode() + b'\r\n'
            b'--' + boundary + b'\r\n'
            b'Content-Disposition: form-data; name="file"; filename="licence.jpg"\r\n'
            b'Content-Type: image/jpeg\r\n\r\n'
            + image_bytes + b'\r\n'
            b'--' + boundary + b'--\r\n'
        )
        req = urllib.request.Request(
            f'{url}/ocr',
            data=body,
            method='POST',
            headers={'Content-Type': f'multipart/form-data; boundary={boundary.decode()}'},
        )
        try:
            import time as _time
            with urllib.request.urlopen(req, timeout=TUNNEL_HTTP_TIMEOUT) as r:
                data = r.read().decode()
                payload = json.loads(data)
                if isinstance(payload, dict):
                    return payload
                logger.warning('[ocr_client][tunnel] server returned non-dict JSON: %s',
                               data[:200])
                return None
        except urllib.error.HTTPError as exc:
            body_err = ''
            try:
                body_err = exc.read().decode()[:200]
            except Exception:
                pass
            logger.warning('[ocr_client][tunnel] HTTP %s attempt %s%s',
                           exc.code, attempt,
                           f' — {body_err}' if body_err else '')
            if exc.code == 502 and attempt <= TUNNEL_RETRIES:
                import time as _time
                _time.sleep(TUNNEL_502_GRACE_S)
                continue
            if exc.code == 401:
                logger.error('[ocr_client][tunnel] 401 — check COLAB_OCR_SECRET in .env '
                             'matches SHARED_SECRET in the remote notebook server.')
            last_error = f'HTTP {exc.code}: {exc.reason}'
            break
        except Exception as exc:
            last_error = f'{type(exc).__name__}: {exc}'
            logger.warning('[ocr_client][tunnel] attempt %s failed: %s', attempt, last_error)
            if _is_dns_error(exc):
                logger.warning(
                    '[ocr_client][tunnel] DNS resolution failure (attempt %s) — '
                    'aborting retries early, local fallback will run.', attempt)
                break
            if attempt <= TUNNEL_RETRIES:
                import time as _time
                _time.sleep(5 * attempt)
                continue
            break

    logger.warning('[ocr_client][tunnel] failed — last error: %s', last_error)
    return None


# ═══════════════════════════════════════════════════════════════════════════════
# Mode 2: AWS Textract AnalyzeDocument (FORMS + TABLES)
# ═══════════════════════════════════════════════════════════════════════════════

EXPIRY_KEY_PATTERNS = [
    # English
    r'\bexpir(?:y|ation|es)?\b',
    r'\bvalid\s*(?:until|to|till|thru)\b',
    r'\bdate\s*of\s*expir(?:y|ation)\b',
    r'\bvalidity\b',
    r'\bexpire[sd]?\b',
    # SADC / RTSA layout codes
    r'\b4\s*b\b',
    # Common abbreviations
    r'\bexp\.?\s*dt\b',
    r'\bvalid\b',
    # Local language variants
    r'\bukubelethwa\b',
    r'\bkusweka\b',
]

_DATE_PATTERNS = [
    # ISO-ish: 2024-12-31 / 2024/12/31 / 2024.12.31
    r'\b(20\d{2})[-/\.](\d{1,2})[-/\.](\d{1,2})\b',
    # DMY: 31-12-2024 / 31/12/2024 / 31.12.2024
    r'\b(\d{1,2})[-/\.](\d{1,2})[-/\.](20\d{2})\b',
    # Short year: 31/12/24
    r'\b(\d{1,2})[-/\.](\d{1,2})[-/\.](\d{2})\b',
    # Month name: 31 Dec 2024 / 31 December 2024 / Dec 31, 2024
    r'\b(\d{1,2})\s*(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s*,?\s*(20\d{2})\b',
    r'\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s*(\d{1,2})[,\s]+(20\d{2})\b',
]

_MONTH_MAP = {
    'jan': 1, 'january': 1, 'feb': 2, 'february': 2,
    'mar': 3, 'march': 3, 'apr': 4, 'april': 4, 'may': 5,
    'jun': 6, 'june': 6, 'jul': 7, 'july': 7,
    'aug': 8, 'august': 8, 'sep': 9, 'sept': 9, 'september': 9,
    'oct': 10, 'october': 10, 'nov': 11, 'november': 11,
    'dec': 12, 'december': 12,
}


def _health_check_textract(result: dict) -> dict:
    key_id, secret, region = _get_aws_keys()
    try:
        import boto3
        client = boto3.client(
            'textract',
            aws_access_key_id=key_id,
            aws_secret_access_key=secret,
            region_name=region,
        )
        # Fastest legitimate no-op: DetectDocumentText with 1-pixel blank JPEG.
        tiny = _make_blank_jpeg_bytes()
        resp = client.detect_document_text(
            Document={'Bytes': tiny})
        blocks = resp.get('Blocks', [])
        result['ok'] = True
        result['server_response'] = {
            'region': region,
            'endpoint': client._endpoint.host if hasattr(client, '_endpoint') else None,
            'detect_blocks_count': len(blocks),
        }
        logger.info('[ocr_client][textract] health OK (region=%s, blocks=%d)',
                    region, len(blocks))
    except Exception as exc:
        result['error'] = f'{type(exc).__name__}: {exc}'
        logger.warning('[ocr_client][textract] health failed: %s', result['error'])
    return result


def _call_aws_textract(image_bytes: bytes) -> dict | None:
    """Call Textract AnalyzeDocument and return a payload dict in the same
    shape that _parse_response accepts.

    LINE blocks + FORMS key-value pairs are merged into one list of lines
    (FORMS pairs are rendered as synthetic "key : value" lines) so they all
    flow through the same shared licence-expiry heuristic _lines_to_payload
    used by Azure Read. No duplicated logic between providers."""
    import time as _time
    t0 = _time.time()
    key_id, secret, region = _get_aws_keys()
    try:
        import boto3
        client = boto3.client(
            'textract',
            aws_access_key_id=key_id,
            aws_secret_access_key=secret,
            region_name=region,
        )
        resp = client.analyze_document(
            Document={'Bytes': image_bytes},
            FeatureTypes=['FORMS', 'TABLES'],
        )
    except Exception as exc:
        logger.warning('[ocr_client][textract] API call failed: %s: %s',
                       type(exc).__name__, exc)
        return None

    blocks = resp.get('Blocks', [])
    logger.info('[ocr_client][textract] analyze_document returned %d blocks in %.1fs',
                len(blocks), _time.time() - t0)

    # ── 1. Collect plain LINE block text
    all_lines: list[str] = [
        b['Text'] for b in blocks
        if b.get('BlockType') == 'LINE' and b.get('Text')
    ]

    # ── 2. Append FORMS key-value pairs as synthetic "KEY : VALUE" lines so
    #        the shared _lines_to_payload KV splitter sees them too.
    id_to_block = {b['Id']: b for b in blocks if 'Id' in b}
    for b in blocks:
        if b.get('BlockType') != 'KEY_VALUE_SET' or b.get('EntityTypes') != ['KEY']:
            continue
        key_text = _join_children_text(b, id_to_block)
        if not key_text:
            continue
        value_text = ''
        for rel in b.get('Relationships', []):
            if rel.get('Type') == 'VALUE':
                for vid in rel.get('Ids', []):
                    vblock = id_to_block.get(vid)
                    if vblock:
                        value_text = _join_children_text(vblock, id_to_block)
                        break
        if value_text:
            all_lines.append(f"{key_text.strip()} : {value_text.strip()}")

    return _lines_to_payload(all_lines, source_label='aws_textract')


# ── Textract helpers ──────────────────────────────────────────────────────────

def _join_children_text(block: dict, id_to_block: dict) -> str:
    parts: list[str] = []
    for rel in block.get('Relationships', []):
        if rel.get('Type') != 'CHILD':
            continue
        for cid in rel.get('Ids', []):
            child = id_to_block.get(cid)
            if child is None:
                continue
            if child.get('BlockType') == 'WORD' and child.get('Text'):
                parts.append(child['Text'])
            elif child.get('BlockType') == 'SELECTION_ELEMENT':
                parts.append(child.get('SelectionStatus', ''))
    return ' '.join(p for p in parts if p)


def _extract_all_dates(text: str) -> list[datetime.date]:
    """Run every date regex against a single string, return a list of unique dates."""
    out: list[datetime.date] = []
    for pat in _DATE_PATTERNS:
        for m in re.finditer(pat, text, flags=re.IGNORECASE):
            try:
                d = _interpret_date_match(m, pat)
            except Exception:
                continue
            if d is not None and d not in out:
                out.append(d)
    return out


def _interpret_date_match(m: re.Match, pattern: str) -> datetime.date | None:
    groups = m.groups()
    # ISO (yyyy-mm-dd) — indices 0,1,2 = y,m,d
    if '20\\d{2})[-/\\.](\\d{1,2})[-/\\.](\\d{1,2})' in pattern:
        y, mo, d = int(groups[0]), int(groups[1]), int(groups[2])
    # DMY-long (dd-mm-20yy) — indices 0,1,2 = d,m,y
    elif '(\\d{1,2})[-/\\.](\\d{1,2})[-/\\.](20\\d{2})' in pattern:
        d, mo, y = int(groups[0]), int(groups[1]), int(groups[2])
    # DMY-short (dd-mm-yy) — 2-digit year
    elif '(\\d{1,2})[-/\\.](\\d{1,2})[-/\\.](\\d{2})' in pattern:
        d, mo, yy = int(groups[0]), int(groups[1]), int(groups[2])
        y = 2000 + yy if yy < 80 else 1900 + yy
    # Month name — dd Mon yyyy
    elif '(\\d{1,2})\\s*(Jan' in pattern:
        d, mo_name, y = int(groups[0]), groups[1].lower(), int(groups[2])
        mo = _MONTH_MAP.get(mo_name)
        if mo is None:
            return None
    # Month name — Mon dd, yyyy
    elif '(Jan' in pattern and groups:
        mo_name, d, y = groups[0].lower(), int(groups[1]), int(groups[2])
        mo = _MONTH_MAP.get(mo_name)
        if mo is None:
            return None
    else:
        return None

    mo = int(mo)
    d = int(d)
    y = int(y)
    if not (1 <= mo <= 12 and 1 <= d <= 31 and 1900 <= y <= 2100):
        return None
    try:
        return datetime.date(y, mo, d)
    except ValueError:
        return None


def _make_blank_jpeg_bytes() -> bytes:
    """Return a valid 1×1 white JPEG for light weight connectivity tests."""
    import io as _io
    try:
        from PIL import Image
        img = Image.new('RGB', (1, 1), (255, 255, 255))
        buf = _io.BytesIO()
        img.save(buf, format='JPEG')
        return buf.getvalue()
    except Exception:
        return (
            b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01"
            b"\x00\x01\x00\x00\xff\xdb\x00C\x00\x08\x06\x06\x07\x06\x05\x08"
            b"\x07\x07\x07\t\t\x08\n\x0c\x14\r\x0c\x0b\x0b\x0c\x19"
            b"\x12\x13\x0f\x14\x1d\x1a\x1f\x1e\x1d\x1a\x1c\x1c \"$."
            b" \"%.\x1c\x1c(7),01444\x1f'9=82<.342\xff\xc0\x00\x0b\x08"
            b"\x00\x01\x00\x01\x01\x01\x11\x00\xff\xc4\x00\x14\x00\x01\x00"
            b"\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
            b"\xff\xc4\x00\x14\x10\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00"
            b"\x00\x00\x00\x00\x00\x00\x00\x00\xff\xda\x00\x08\x01\x01\x00"
            b"\x00?\x00T\x9f\xff\xd9"
        )


# ═══════════════════════════════════════════════════════════════════════════════
# Mode 3: Azure AI Vision Read API (REST, uses requests; F0 free tier)
# ═══════════════════════════════════════════════════════════════════════════════

AZURE_READ_POLL_MAX = 30
AZURE_READ_POLL_S   = 2
AZURE_HTTP_TIMEOUT  = 60


def _health_check_azure(result: dict) -> dict:
    """Azure Read health check — POST a 1×1 JPEG, poll until succeeded/failed,
    confirm 202 → GET → status report cycle works. This validates: key validity,
    endpoint correctness, F0 throttling NOT currently active, network reachable."""
    key, endpoint = _get_azure_keys()
    try:
        import requests
    except ImportError as exc:
        result['error'] = (
            f"Azure Vision requires `requests`. {type(exc).__name__}: {exc}")
        logger.error('[ocr_client][azure] requests lib missing')
        return result

    try:
        tiny = _make_blank_jpeg_bytes()
        submit = requests.post(
            f"{endpoint}/computervision/readanalyze",
            headers={
                'Ocp-Apim-Subscription-Key': key,
                'Content-Type': 'application/octet-stream',
            },
            params={'api-version': '3.2', 'language': 'en'},
            data=tiny,
            timeout=AZURE_HTTP_TIMEOUT,
        )
        if submit.status_code != 202:
            detail = ''
            try:
                detail = submit.text[:400]
            except Exception:
                pass
            result['error'] = (
                f'Azure submit HTTP {submit.status_code} (expected 202). '
                f'detail: {detail or submit.reason}'
            )
            logger.warning('[ocr_client][azure] submit returned %s: %s',
                           submit.status_code, detail[:200])
            return result
        op_url = submit.headers.get('Operation-Location')
        if not op_url:
            result['error'] = 'Azure submit 202 but missing Operation-Location header.'
            logger.warning('[ocr_client][azure] %s', result['error'])
            return result

        status = 'notStarted'
        last_body = {}
        import time as _time
        for _ in range(AZURE_READ_POLL_MAX):
            poll = requests.get(
                op_url,
                headers={'Ocp-Apim-Subscription-Key': key},
                timeout=AZURE_HTTP_TIMEOUT,
            )
            if poll.status_code != 200:
                result['error'] = (
                    f'Azure poll HTTP {poll.status_code}: {poll.text[:300]}')
                logger.warning('[ocr_client][azure] poll status %s', poll.status_code)
                return result
            last_body = poll.json()
            status = last_body.get('status') or status
            if status in ('succeeded', 'failed'):
                break
            _time.sleep(AZURE_READ_POLL_S)

        if status == 'succeeded':
            lines_count = 0
            for rr in (last_body.get('analyzeResult') or {}).get('readResults', []):
                lines_count += len(rr.get('lines', []))
            result['ok'] = True
            result['server_response'] = {
                'endpoint': endpoint,
                'submit_status': submit.status_code,
                'final_status': status,
                'lines_count': lines_count,
            }
            logger.info('[ocr_client][azure] health OK (%d lines)', lines_count)
            return result
        result['error'] = (
            f'Azure Read finished with status={status!r}. '
            f'Last body: {str(last_body)[:400]}'
        )
        logger.warning('[ocr_client][azure] health ended with status=%s', status)
    except Exception as exc:
        result['error'] = f'{type(exc).__name__}: {exc}'
        logger.warning('[ocr_client][azure] health failed: %s', result['error'])
    return result


def _call_azure_vision(image_bytes: bytes) -> dict | None:
    """Azure Read API — 2-step REST call, then reuse the Textract LINE-block
    heuristic over the same extracted line corpus. Shared expiry regexes,
    shared date parsing, shared date-selection logic → output contract
    byte-for-byte identical to Textract/Gemini so nothing downstream breaks."""
    import time as _time
    key, endpoint = _get_azure_keys()
    t0 = _time.time()
    try:
        import requests
    except ImportError as exc:
        logger.error('[ocr_client][azure] requests not installed: %s', exc)
        return None

    try:
        mime = _detect_mime(image_bytes)
        submit = requests.post(
            f"{endpoint}/computervision/readanalyze",
            headers={
                'Ocp-Apim-Subscription-Key': key,
                'Content-Type': mime,
            },
            params={'api-version': '3.2'},
            data=image_bytes,
            timeout=AZURE_HTTP_TIMEOUT,
        )
        if submit.status_code != 202:
            logger.warning('[ocr_client][azure] submit HTTP %s: %s',
                           submit.status_code, submit.text[:300])
            return None
        op_url = submit.headers.get('Operation-Location')
        if not op_url:
            logger.warning('[ocr_client][azure] 202 response missing Operation-Location')
            return None

        status = 'notStarted'
        last_body = {}
        for _ in range(AZURE_READ_POLL_MAX):
            poll = requests.get(
                op_url,
                headers={'Ocp-Apim-Subscription-Key': key},
                timeout=AZURE_HTTP_TIMEOUT,
            )
            if poll.status_code != 200:
                logger.warning('[ocr_client][azure] poll HTTP %s: %s',
                               poll.status_code, poll.text[:200])
                return None
            last_body = poll.json()
            status = last_body.get('status') or status
            if status in ('succeeded', 'failed'):
                break
            _time.sleep(AZURE_READ_POLL_S)

        if status != 'succeeded':
            logger.warning('[ocr_client][azure] operation did not succeed; status=%s',
                           status)
            return None
    except Exception as exc:
        logger.warning('[ocr_client][azure] API call failed: %s: %s',
                       type(exc).__name__, exc)
        return None

    all_lines: list[str] = []
    for rr in (last_body.get('analyzeResult') or {}).get('readResults', []):
        for line in rr.get('lines', []) or []:
            text = (line.get('text') or '').strip()
            if text:
                all_lines.append(text)
    logger.info('[ocr_client][azure] analyze returned %d lines in %.1fs',
                len(all_lines), _time.time() - t0)

    return _lines_to_payload(all_lines, source_label='azure_vision')


# ── Shared heuristic for line-based OCR backends (Textract LINEs, Azure Read) ──

def _lines_to_payload(all_lines: list[str], source_label: str = '') -> dict:
    """Given a list of OCR lines (print-read), apply the 6-step licence-expiry
    heuristic. Used by both Textract (LINE blocks) and Azure Read so the same
    logic drives both and downstream consumers get identical contracts."""

    all_lines_joined = '\n'.join(all_lines)

    # ── Step 1+2: Azure Read is print-only, no FORM key/value tree.
    #             Build a "pseudo key-value map" by splitting each line on
    #             the first ':' / '=' / '—' so we still score labelled dates.
    key_value_map: dict[str, str] = {}
    for line in all_lines:
        for sep in (':', '=', '—', '–'):
            if sep in line:
                k, _, v = line.partition(sep)
                kk, vv = k.strip().lower(), v.strip()
                if kk and vv:
                    key_value_map[kk] = vv
                    break

    # ── Step 3: For every key matching an expiry keyword, extract dates
    candidate_dates: list[datetime.date] = []
    keywords_found: list[str] = []

    for key, value in key_value_map.items():
        matched_keyword = None
        for pat in EXPIRY_KEY_PATTERNS:
            if re.search(pat, key, flags=re.IGNORECASE):
                matched_keyword = pat
                break
        if matched_keyword:
            if matched_keyword not in keywords_found:
                keywords_found.append(matched_keyword)
            for d in _extract_all_dates(value):
                if d not in candidate_dates:
                    candidate_dates.append(d)

    # ── Step 4: Also extract dates from matching lines inline
    for line in all_lines:
        low = line.lower()
        matched_keyword = None
        for pat in EXPIRY_KEY_PATTERNS:
            if re.search(pat, low, flags=re.IGNORECASE):
                matched_keyword = pat
                break
        if matched_keyword:
            if matched_keyword not in keywords_found:
                keywords_found.append(matched_keyword)
            for d in _extract_all_dates(line):
                if d not in candidate_dates:
                    candidate_dates.append(d)

    # ── Step 5: All dates anywhere
    all_doc_dates: list[datetime.date] = []
    for line in all_lines:
        all_doc_dates.extend(_extract_all_dates(line))
    all_doc_dates_sorted = sorted(set(all_doc_dates))

    keywords_clean = []
    for kw in keywords_found:
        kw_label = re.sub(r'[^A-Za-z0-9 ]+', ' ', kw).strip()
        if kw_label and kw_label not in keywords_clean:
            keywords_clean.append(kw_label)

    # ── Step 6: Choose expiry date
    today = datetime.date.today()
    expiry_date: datetime.date | None = None
    status = 'inconclusive'
    message = ''

    if candidate_dates:
        plausible = [d for d in candidate_dates if d >= today - datetime.timedelta(days=30)]
        pool = plausible or candidate_dates
        expiry_date = max(pool)
    elif len(all_doc_dates_sorted) >= 1:
        latest = all_doc_dates_sorted[-1]
        if today - datetime.timedelta(days=365 * 20) <= latest <= today + datetime.timedelta(days=365 * 20):
            expiry_date = latest
            message = (
                f"{source_label or 'OCR'}: no explicit expiry key detected. "
                f"Best guess is the latest date on the document ({latest.isoformat()})."
            )
        else:
            message = (
                f"{source_label or 'OCR'}: found dates but none within a "
                f"40-year window around today."
            )
    else:
        message = (
            f"{source_label or 'OCR'}: no dates detected on the document. "
            f"Manual review recommended."
        )

    if expiry_date:
        expired = expiry_date < today
        status = 'failed' if expired else 'passed'
        if not message:
            what = 'expired' if expired else 'valid'
            message = (
                f"{source_label or 'OCR'} OCR: licence {what} — "
                f"expiry {expiry_date.strftime('%Y-%m-%d')}."
            )
    else:
        status = 'inconclusive'
        if not message:
            message = (
                f"{source_label or 'OCR'} OCR: could not determine expiry date. "
                f"Manual review recommended."
            )

    found_dates_iso = [d.isoformat() for d in all_doc_dates_sorted]
    payload = {
        'status':         status,
        'expiry_date':    expiry_date.isoformat() if expiry_date else None,
        'message':        message,
        'found_dates':    found_dates_iso,
        'keywords_found': keywords_clean,
    }
    logger.info('[ocr_client][%s] -> status=%s expiry=%s found_dates=%d',
                source_label or 'lines', payload['status'],
                payload['expiry_date'], len(payload['found_dates']))
    return payload


# ═══════════════════════════════════════════════════════════════════════════════
# Mode 4: Hugging Face Serverless Inference API (NO CREDIT CARD)
# ═══════════════════════════════════════════════════════════════════════════════

HF_HTTP_TIMEOUT = 120
HF_INFERENCE_HOST = 'https://router.huggingface.co/v1/chat/completions'


# ── OCR.space ─────────────────────────────────────────────────────────────────

OCRSPACE_ENDPOINT = 'https://api.ocr.space/parse/image'
OCRSPACE_TIMEOUT  = 60   # seconds

MAX_EXPIRY_YEARS_OUT = 15  # Zambian licences don't run longer than this

def _plausible(d, today):
    """Reject dates that can't realistically be a licence expiry."""
    return today <= d <= today.replace(year=today.year + MAX_EXPIRY_YEARS_OUT)

def _call_ocrspace(image_bytes: bytes) -> dict | None:
    """
    Send image_bytes to the OCR.space API using Engine 2.

    Engine 2 is OCR.space's neural-network engine, optimised for
    alphanumeric text and dates — handles 0/O, 1/I, S/5 confusion
    better than Engine 1 (which is Tesseract-based).

    Free tier: 25,000 requests/month, 1 MB file size limit.
    Returns a standard payload dict or None on any failure.
    """
    import time as _time

    key = _get_ocrspace_key()
    if not key:
        return None

    try:
        import requests
    except ImportError:
        logger.error('[ocr_client][ocrspace] requests lib not installed')
        return None

    mime = _detect_mime(image_bytes)
    ext  = {'image/jpeg': 'jpg', 'image/png': 'png',
             'image/webp': 'webp', 'image/heic': 'jpg'}.get(mime, 'jpg')

    t0 = _time.time()
    try:
        resp = requests.post(
            OCRSPACE_ENDPOINT,
            files={'file': (f'licence.{ext}', image_bytes, mime)},
            data={
                'apikey':      key,
                'language':    'eng',
                'OCREngine':   '2',          # Engine 2 — neural, better for dates
                'isOverlayRequired': 'false',
                'detectOrientation': 'true',
                'scale':       'true',
                'isTable':     'false',
            },
            timeout=OCRSPACE_TIMEOUT,
        )
    except Exception as exc:
        logger.warning('[ocr_client][ocrspace] request failed: %s: %s',
                       type(exc).__name__, exc)
        return None

    if resp.status_code != 200:
        logger.warning('[ocr_client][ocrspace] HTTP %s: %s',
                       resp.status_code, resp.text[:200])
        return None

    try:
        data = resp.json()
    except Exception:
        logger.warning('[ocr_client][ocrspace] non-JSON response: %s',
                       resp.text[:200])
        return None

    # OCR.space returns an error code in the JSON even on HTTP 200
    exit_code = data.get('OCRExitCode', 0)
    if exit_code not in (1, 2):   # 1=parsed, 2=partially parsed
        err_msg = data.get('ErrorMessage') or data.get('ErrorDetails') or ''
        logger.warning('[ocr_client][ocrspace] exit code %s: %s',
                       exit_code, err_msg)
        return None

    # Extract raw text from all parsed pages
    results = data.get('ParsedResults') or []
    raw_text = ' '.join(
        (r.get('ParsedText') or '') for r in results
    ).strip()

    if not raw_text:
        logger.warning('[ocr_client][ocrspace] empty parsed text')
        return None

    logger.info('[ocr_client][ocrspace] OCR.space Engine 2 returned %d chars '
                'in %.1fs', len(raw_text), _time.time() - t0)

    # Pass the raw text through the same date-extraction logic used by
    # the local Tesseract pipeline so the output format is identical.
    try:
        from .ocr_utils import (
            _fix_common_ocr_errors,
            _sadc_layout_date,
            _sadc_issue_date,
            find_fuzzy_keywords_and_spans,
            locate_date_matches,
            dates_near_keywords,
            _build_result,
        )
        import datetime

        today     = datetime.date.today()
        fixed     = _fix_common_ocr_errors(raw_text.upper())
        kw, spans = find_fuzzy_keywords_and_spans(fixed)
        dm        = locate_date_matches(fixed)
        all_dates = [d['date'] for d in dm]

        # Diagnostic: always log what we actually extracted, success or not
        logger.info(
            '[ocr_client][ocrspace] raw_text=%r keywords=%s all_dates=%s',
            fixed[:300], kw, all_dates,
        )

        # Step 1: SADC 4b label (Zambian licence layout)
        sadc = _sadc_layout_date(fixed)
        sadc_issue = _sadc_issue_date(fixed)
        if sadc:
            result = _build_result(sadc, 'ocrspace', kw, all_dates, today)
            result['issue_date'] = sadc_issue
            return result

        # Step 2: keyword proximity
        if kw:
            nearby = dates_near_keywords(fixed, spans, dm)
            plausible_nearby = [d for d in nearby if _plausible(d, today)]
            if plausible_nearby:
                result = _build_result(max(plausible_nearby), 'ocrspace', kw, all_dates, today)
                result['issue_date'] = sadc_issue
                return result
            future = [d for d in all_dates if d > today and _plausible(d, today)]
            if future:
                result = _build_result(max(future), 'ocrspace', kw, all_dates, today)
                result['issue_date'] = sadc_issue
                return result
            plausible_all = [d for d in all_dates if _plausible(d, today)]
            if plausible_all:
                result = _build_result(max(plausible_all), 'ocrspace', kw, all_dates, today)
                result['issue_date'] = sadc_issue
                return result

        # Step 3: any future, plausible date as last resort
        future = [d for d in all_dates if d > today and _plausible(d, today)]
        if future:
            result = _build_result(max(future), 'ocrspace', kw, all_dates, today)
            result['issue_date'] = sadc_issue
            return result

        logger.info('[ocr_client][ocrspace] no expiry date found in OCR text')
        return None

    except Exception as exc:
        logger.warning('[ocr_client][ocrspace] date extraction failed: %s', exc)
        return None

_HF_USER_PROMPT = """Examine this driver's licence image carefully. Extract the licence expiry / validity date.

Reply with ONLY a JSON object — no markdown, no extra words — exactly this shape:
{
  "status":      "passed" | "failed" | "inconclusive",
  "expiry_date": "YYYY-MM-DD" or null,
  "message":     "one-sentence human-readable explanation",
  "found_dates": ["YYYY-MM-DD", ...],
  "keywords_found": ["expiry", ...]
}

Rules:
- "passed"       = licence present and NOT expired yet
- "failed"       = licence present and HAS expired
- "inconclusive" = image unreadable, no date found, or not a licence
- expiry_date    = most likely expiry/validity date as ISO-8601, or null
- found_dates    = ALL dates you can read anywhere in the image (ISO-8601), may be empty
- keywords_found = label words spotted (e.g. "expiry", "valid until", "4b")
- Do NOT write any text outside the JSON object. No code fences."""


def _health_check_huggingface(result: dict) -> dict:
    """Hugging Face health check — POST a 1×1 JPEG with a short text-only
    prompt to verify: token is valid READ token, network to HF serverless is
    up, configured model exists, not currently being cold-loaded (422/503).
    Falls back to a lightweight `whoami` call via /api/whoami-v2 if the
    inference endpoint is too busy."""
    hf_token, hf_model = _get_hf_keys()
    try:
        import requests
    except ImportError as exc:
        result['error'] = (
            f"Hugging Face Inference requires `requests`. "
            f"{type(exc).__name__}: {exc}")
        logger.error('[ocr_client][huggingface] requests lib missing')
        return result

    # Fastest path: call the HF API whoami endpoint to validate the token.
    try:
        whoami = requests.get(
            'https://huggingface.co/api/whoami-v2',
            headers={'Authorization': f'Bearer {hf_token}'},
            timeout=15,
        )
        if whoami.status_code == 401:
            result['error'] = (
                'Hugging Face token rejected (HTTP 401). Go to '
                'https://huggingface.co/settings/tokens and create a new '
                'READ token — make sure Role = "Read".')
            logger.warning('[ocr_client][huggingface] HF token 401')
            return result
        if whoami.status_code != 200:
            logger.info('[ocr_client][huggingface] whoami HTTP %s, '
                        'falling back to inference probe', whoami.status_code)
        else:
            info = whoami.json()
            result['ok'] = True
            result['server_response'] = {
                'hf_user': info.get('name') or info.get('fullname') or 'ok',
                'configured_model': hf_model,
                'auth': 'validated via whoami',
            }
            logger.info('[ocr_client][huggingface] health OK via whoami: user=%s',
                        info.get('name') or info.get('fullname'))
            return result
    except Exception as exc:
        logger.info('[ocr_client][huggingface] whoami probe skipped: %s: %s',
                    type(exc).__name__, exc)

    # Fallback: probe the inference endpoint itself with a tiny prompt.
    try:
        probe = requests.post(
            HF_INFERENCE_HOST,
            headers={'Authorization': f'Bearer {hf_token}'},
            json={'model': hf_model,
                  'messages': [{'role': 'user', 'content': 'Reply with exactly: {"ok":true}'}],
                  'max_tokens': 16, 'temperature': 0},
            timeout=30,
        )
        if probe.status_code == 200:
            result['ok'] = True
            result['server_response'] = {
                'configured_model': hf_model,
                'inference_status': probe.status_code,
            }
            logger.info('[ocr_client][huggingface] health OK via inference probe')
            return result
        if probe.status_code in (422, 503):
            # 503 = model loading; 422 = model not supported for HF serverless
            result['error'] = (
                f'Hugging Face model {hf_model!r} not ready '
                f'(HTTP {probe.status_code}). Try again in 30s, or switch '
                f'HF_VISION_MODEL to "Qwen/Qwen2-VL-7B-Instruct".')
            logger.warning('[ocr_client][huggingface] probe %s: %s',
                           probe.status_code, probe.text[:200])
            return result
        result['error'] = (
            f'Hugging Face inference HTTP {probe.status_code}: '
            f'{probe.text[:300]}')
        logger.warning('[ocr_client][huggingface] probe HTTP %s',
                       probe.status_code)
    except Exception as exc:
        result['error'] = f'{type(exc).__name__}: {exc}'
        logger.warning('[ocr_client][huggingface] health failed: %s', result['error'])
    return result


def _call_huggingface(image_bytes: bytes) -> dict | None:
    """Hugging Face Serverless Inference — vision model with JSON prompt.

    Approach (works on HF serverless without any SDK):
      1. Build the HF chat-messages style payload with:
         - system content: the OCR JSON contract
         - user content: [{"type": "image", "image": base64},
                          {"type": "text", "text": prompt}]
      2. POST to /models/{model} with the HF serverless API.
      3. Poll for 200 vs 503 (loading). On 503, wait 3s and retry up to 4x
         (HF cold-loads models for free tier on first request).
      4. Parse the returned text through the shared _extract_json helper so
         output contract matches Gemini / Textract / Azure exactly."""
    import time as _time
    hf_token, hf_model = _get_hf_keys()
    t0 = _time.time()
    try:
        import requests
    except ImportError as exc:
        logger.error('[ocr_client][huggingface] requests not installed: %s', exc)
        return None

    mime = _detect_mime(image_bytes)
    image_b64 = base64.b64encode(image_bytes).decode('ascii')
    data_uri = f'data:{mime};base64,{image_b64}'

    # Hugging Face Serverless API accepts the TGI `messages` format with
    # `image_url` content parts (OpenAI-compatible) for vision models.
    payload = {
        'model': hf_model,
        'messages': [
            {'role': 'system',
             'content': _SYSTEM_PROMPT},
            {'role': 'user',
             'content': [
                 {'type': 'image_url',
                  'image_url': {'url': data_uri}},
                 {'type': 'text',
                  'text': _HF_USER_PROMPT},
             ]},
        ],
        'max_tokens': 512,
        'temperature': 0,
        'stream': False,
    }

    # Some HF serverless vision models prefer a different input format
    # (single prompt + inputs dict). If the messages format fails, we'll
    # try the fallback below. But first attempt the standard messages path
    # since that's what Qwen2-VL and newer VLMs support.

    last_error = None
    for attempt in range(1, 5):
        try:
            r = requests.post(
                HF_INFERENCE_HOST,
                headers={
                    'Authorization': f'Bearer {hf_token}',
                    'Content-Type': 'application/json',
                },
                json=payload,
                timeout=HF_HTTP_TIMEOUT,
            )
            if r.status_code == 200:
                raw = r.json()
                raw_text = ''
                # Handle TGI /messages: [{generated_text: ...}], or {choices:[{message:{content:...}}]}
                if isinstance(raw, list) and raw:
                    raw_text = (
                        raw[0].get('generated_text')
                        or raw[0].get('content')
                        or ''
                    )
                elif isinstance(raw, dict):
                    choices = raw.get('choices') or []
                    if choices:
                        msg = choices[0].get('message') or {}
                        raw_text = msg.get('content') or ''
                    else:
                        raw_text = raw.get('generated_text') or raw.get('text', '')
                if not isinstance(raw_text, str):
                    raw_text = str(raw_text)
                raw_text = raw_text.strip()
                if not raw_text:
                    logger.warning('[ocr_client][huggingface] empty 200 '
                                   'response, full body: %s', str(raw)[:400])
                    return None
                parsed = _extract_json(raw_text)
                if parsed is None:
                    logger.warning('[ocr_client][huggingface] non-JSON '
                                   'response (first 300 chars): %s',
                                   raw_text[:300])
                    # Give _lines_to_payload a shot if the model wrote text
                    # rather than JSON — same as Textract/Azure fallback.
                    parsed = _lines_to_payload(
                        [ln.strip() for ln in raw_text.splitlines() if ln.strip()],
                        source_label='huggingface',
                    )
                logger.info('[ocr_client][huggingface] call OK in %.1fs',
                            _time.time() - t0)
                return parsed
            if r.status_code == 503:
                # Model is being cold-loaded on HF serverless — wait a bit.
                wait_s = 3 * attempt
                logger.info('[ocr_client][huggingface] 503 attempt %s, '
                            'waiting %ss for model cold-load', attempt, wait_s)
                _time.sleep(wait_s)
                continue
            if r.status_code == 401:
                logger.error('[ocr_client][huggingface] 401 — HF_TOKEN bad. '
                             'Create a new READ token at '
                             'https://huggingface.co/settings/tokens')
                return None
            if r.status_code == 422:
                # 422 from HF serverless = messages format not supported
                # by this model. Retry once with the simpler "text + inline
                # <image>" prompt fallback (many HF VLMs accept <image>
                # placeholder tokens in a plain text input).
                if attempt == 1:
                    fallback_payload = {
                        'inputs': (
                            '<image>\n\n' + _SYSTEM_PROMPT + '\n\n'
                            + _HF_USER_PROMPT
                        ),
                        'parameters': {
                            'max_new_tokens': 512,
                            'temperature': 0,
                        },
                    }
                    # Post with image as raw bytes in a multipart form
                    import io as _io
                    files = {
                        'inputs': (None, fallback_payload['inputs']),
                        'parameters': (None, json.dumps(
                            fallback_payload['parameters'])),
                        'image': ('licence.jpg', _io.BytesIO(image_bytes),
                                  mime),
                    }
                    try:
                        r2 = requests.post(
                            HF_INFERENCE_HOST,
                            headers={
                                'Authorization': f'Bearer {hf_token}',
                            },
                            files=files,
                            timeout=HF_HTTP_TIMEOUT,
                        )
                        if r2.status_code == 200:
                            raw2 = r2.json()
                            raw_text2 = ''
                            if isinstance(raw2, list) and raw2:
                                raw_text2 = (
                                    raw2[0].get('generated_text')
                                    or str(raw2[0])
                                )
                            elif isinstance(raw2, dict):
                                raw_text2 = (
                                    raw2.get('generated_text')
                                    or str(raw2)
                                )
                            if raw_text2:
                                parsed2 = _extract_json(str(raw_text2))
                                if parsed2:
                                    logger.info(
                                        '[ocr_client][huggingface] call OK '
                                        'via multipart fallback in %.1fs',
                                        _time.time() - t0)
                                    return parsed2
                                parsed2 = _lines_to_payload(
                                    [ln.strip() for ln in str(raw_text2)
                                     .splitlines() if ln.strip()],
                                    source_label='huggingface',
                                )
                                return parsed2
                    except Exception as exc2:
                        logger.info('[ocr_client][huggingface] multipart '
                                    'fallback failed: %s: %s',
                                    type(exc2).__name__, exc2)
                detail = r.text[:300]
                logger.warning('[ocr_client][huggingface] HTTP 422: %s',
                               detail)
                last_error = f'HTTP 422: model {hf_model} does not accept '\
                             f'the chat-messages format. Try '\
                             f'HF_VISION_MODEL="Qwen/Qwen2-VL-7B-Instruct". '\
                             f'Detail: {detail}'
                break
            last_error = f'HTTP {r.status_code}: {r.text[:300]}'
            logger.warning('[ocr_client][huggingface] HTTP %s attempt %s: %s',
                           r.status_code, attempt, last_error)
            _time.sleep(2 * attempt)
        except Exception as exc:
            last_error = f'{type(exc).__name__}: {exc}'
            logger.warning('[ocr_client][huggingface] attempt %s failed: %s',
                           attempt, last_error)
            # DNS failures / name resolution errors are NEVER transient in a
            # way that 4x retries (25+ s) fixes. Abort the loop immediately.
            if _is_dns_error(exc):
                logger.warning(
                    '[ocr_client][huggingface] DNS resolution failure detected '
                    '(attempt %s) — aborting retries early, local fallback will run.',
                    attempt)
                _mark_host_dns_dead('router.huggingface.co')
                break
            _time.sleep(2 * attempt)
    logger.warning('[ocr_client][huggingface] failed after retries: %s',
                   last_error)
    return None


# ═══════════════════════════════════════════════════════════════════════════════
# Mode 5: Direct Gemini API
# ═══════════════════════════════════════════════════════════════════════════════

def _health_check_direct(result: dict) -> dict:
    import urllib.request
    import urllib.error

    api_key = _get_api_key()
    url = (
        f'https://generativelanguage.googleapis.com/v1beta/models?'
        f'key={api_key}&pageSize=10'
    )
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'InsuranceFraudSystem/1.0'})
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = json.loads(resp.read().decode('utf-8'))
            vision_models = [
                m['name'] for m in body.get('models', [])
                if 'generateContent' in m.get('supportedGenerationMethods', [])
            ]
            result['ok'] = True
            result['server_response'] = {'available_models': vision_models[:5]}
            logger.info('[ocr_client][gemini] health OK — %d vision models', len(vision_models))
    except urllib.error.HTTPError as exc:
        body_text = ''
        try:
            body_text = exc.read().decode('utf-8')[:300]
        except Exception:
            pass
        result['error'] = f'HTTP {exc.code}: {body_text or exc.reason}'
        logger.warning('[ocr_client][gemini] health HTTP %s', exc.code)
    except Exception as exc:
        result['error'] = f'{type(exc).__name__}: {exc}'
        logger.warning('[ocr_client][gemini] health failed: %s', result['error'])
    return result


def _call_direct_gemini(image_bytes: bytes) -> dict | None:
    mime_type = _detect_mime(image_bytes)
    try:
        import google.generativeai as genai
        from google.generativeai.types import HarmCategory, HarmBlockThreshold

        genai.configure(api_key=_get_api_key())
        model = genai.GenerativeModel(
            model_name=_get_model(),
            system_instruction=_SYSTEM_PROMPT,
        )
        image_part = {'mime_type': mime_type, 'data': image_bytes}
        response = model.generate_content(
            [image_part, 'Extract the licence expiry date and return the JSON exactly as instructed.'],
            safety_settings={
                HarmCategory.HARM_CATEGORY_HARASSMENT:        HarmBlockThreshold.BLOCK_NONE,
                HarmCategory.HARM_CATEGORY_HATE_SPEECH:       HarmBlockThreshold.BLOCK_NONE,
                HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT: HarmBlockThreshold.BLOCK_NONE,
                HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT: HarmBlockThreshold.BLOCK_NONE,
            },
            generation_config={'temperature': 0, 'max_output_tokens': 1024},
            request_options={'timeout': 10},
        )
    except Exception as exc:
        exc_name = type(exc).__name__
        exc_msg = str(exc)
        logger.warning('[ocr_client][gemini] API call failed: %s: %s',
                       exc_name, exc_msg)
        # 429 ResourceExhausted = quota exceeded.  Don't keep hammering the
        # API — mark Gemini's host as dead for the DNS-cache TTL so the
        # next call skips straight to the next backend.
        if '429' in exc_msg or 'ResourceExhausted' in exc_name or 'quota' in exc_msg.lower():
            _mark_host_dns_dead('generativelanguage.googleapis.com')
        return None

    try:
        raw_text = response.text.strip()
    except Exception as exc:
        logger.warning('[ocr_client][gemini] no response.text: %s', exc)
        return None

    payload = _extract_json(raw_text)
    if payload is None:
        logger.warning('[ocr_client][gemini] non-JSON response (first 200 chars): %s',
                       raw_text[:200])
    return payload


# ═══════════════════════════════════════════════════════════════════════════════
# Shared internal helpers
# ═══════════════════════════════════════════════════════════════════════════════

def _read_image_bytes(image_file):
    """Return image as bytes, or None on read failure. Accepts FieldFile,
    file-like, and str/Path paths."""
    try:
        if hasattr(image_file, 'seek'):
            image_file.seek(0)
        if hasattr(image_file, 'read'):
            return image_file.read()
        with open(image_file, 'rb') as fh:
            return fh.read()
    except Exception as exc:
        logger.warning('[ocr_client] failed to read image file: %s', exc)
        return None


def _detect_mime(image_bytes: bytes) -> str:
    if image_bytes[:4] == b'\x89PNG':
        return 'image/png'
    if image_bytes[:2] == b'\xff\xd8':
        return 'image/jpeg'
    if image_bytes[8:12] == b'WEBP':
        return 'image/webp'
    if image_bytes[4:8] == b'ftyp':
        return 'image/heic'
    return 'image/jpeg'


def _extract_json(text: str) -> dict | None:
    fenced = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    start = text.find('{')
    if start == -1:
        return None

    obj_depth = 0
    arr_depth = 0
    in_string = False
    escape = False
    end = -1
    for i in range(start, len(text)):
        c = text[i]
        if escape:
            escape = False
            continue
        if c == '\\':
            escape = True
            continue
        if c == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if c == '{':
            obj_depth += 1
        elif c == '}':
            obj_depth -= 1
            if obj_depth == 0:
                end = i
                break
        elif c == '[':
            arr_depth += 1
        elif c == ']':
            arr_depth -= 1

    if end == -1:
        candidate = text[start:]
        trailing = ''
        if arr_depth > 0:
            trailing += ']' * arr_depth
        if obj_depth > 0:
            trailing += '}' * obj_depth
        if trailing:
            candidate = candidate + trailing
    else:
        candidate = text[start:end + 1]

    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        pass
    try:
        cleaned = re.sub(r'(?<!\\)\n', ' ', candidate)
        return json.loads(cleaned)
    except json.JSONDecodeError:
        return None


def _parse_response(payload: dict) -> dict | None:
    """Convert provider payload (any of the 3 modes) into the standard
    validate_license_expiry dict. This is SHARED across all modes."""
    if not isinstance(payload, dict):
        return None

    status = payload.get('status', 'inconclusive')
    if status not in ('passed', 'failed', 'inconclusive'):
        status = 'inconclusive'

    message = payload.get('message', '')
    raw_date = payload.get('expiry_date')

    expiry_date = None
    if raw_date:
        try:
            expiry_date = datetime.date.fromisoformat(str(raw_date))
        except (ValueError, TypeError):
            expiry_date = None

    if status in ('passed', 'failed') and expiry_date is None:
        status = 'inconclusive'
        message = message or 'OCR returned a status but no expiry date.'

    found_dates_raw = payload.get('found_dates', [])
    found_dates = []
    for d in found_dates_raw:
        try:
            found_dates.append(str(datetime.date.fromisoformat(str(d))))
        except (ValueError, TypeError):
            pass

    today = datetime.date.today()
    if expiry_date and status == 'inconclusive':
        expired = expiry_date < today
        status = 'failed' if expired else 'passed'
        message = (
            f"OCR: licence {'expired' if expired else 'valid'} — "
            f"expiry {expiry_date.strftime('%Y-%m-%d')}."
        )

    # Status / message fallback so downstream always sees a non-empty string
    if not message:
        message = f"OCR: {status}."
    is_valid = expiry_date is None or expiry_date >= today

    return {
        'is_valid':       is_valid,
        'status':         status,
        'message':        message,
        'keywords_found': payload.get('keywords_found', []),
        'expiry_date':    expiry_date,
        'found_dates':    found_dates,
        'ocr_source':     'gemini',  # caller overrides per-mode label
    }
