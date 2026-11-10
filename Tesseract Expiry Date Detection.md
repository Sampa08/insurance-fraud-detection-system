# Tesseract Expiry Date Detection

> **Workspace:** /home/m-sampa/INSURANCE FRAUD DETECTION SYSTEM v2

---

## How Tesseract Detects the Expiry Date

The expiry-date detection pipeline lives in `claims/ocr_utils.py`, orchestrated by `validate_license_expiry()`. Tesseract is **Steps 1–3** of a four-strategy cascade. Cloud OCR (Gemini / Hugging Face) is Step 0. EasyOCR is Step 4 (last resort).

---

### Step 1 — Image Preprocessing & OCR

**`_preprocess()`** — prepares the image for Tesseract:
- Resizes to 1000–1600px wide
- Converts to grayscale
- Boosts contrast **2.5×** and sharpness **2.0×**

**`_tesseract_text()`** — the raw OCR call:
- Runs `pytesseract.image_to_string()` with `--oem 3 --psm 3 --dpi 300` and a 10s timeout
- **PSM 3** (fully automatic page segmentation) is the primary mode
- Escalates to **PSM 6** (single uniform text block) only if PSM 3 returns fewer than 4 two-digit groups
- Keeps the text with the most digit content between both passes

**`_run_tesseract()`** — the region strategy:
1. Runs Tesseract on the **full image**
2. If already conclusive, stops early
3. Otherwise crops the **right third** of the image and runs again — targets the SADC/RTSA "4b" expiry field on the right side of licences
4. Returns the higher-scoring text with the right-column text appended

---

### Step 1.5 — Error Correction

**`_fix_common_ocr_errors()`** cleans up raw Tesseract output before date extraction:

| # | Fix | Example |
|---|---|---|
| 0 | Collapse spaced single digits | `2 0 2 5` → `2025` |
| 1 | Special chars → `2` | `¢ é °` → `2` |
| 2 | `O`/`o` → `0` in date contexts | `O1/...` → `01/...` |
| 3 | `I`/`l` → `1` between digits | `12l3` → `1213` |
| 4 | `S` → `5` between digits | `12S3` → `1253` |
| 5 | `A` in year → try `2`, `4`, `0` | `20A5` → `2025` |
| 6 | Day 40–49 → subtract 30 | `43/11/2026` → `13/11/2026` |
| 7 | Year ending `8` → correct if RTSA 5-year rule applies | `2028` with issue `2023` → `2026` |
| 8 | Strip stray non-alphanumeric prefix | `@01/07/2025` → `01/07/2025` |
| 9 | Insert missing separators | `01072025` → `01/07/2025` |

---

### Step 2 — SADC Layout Pattern

**`_sadc_layout_date()`** targets the SADC/RTSA licence format:
- Looks for the `4b` field label using regex
- Extracts the first valid date within **120 characters** after the label
- Returns the **max** date found (handles OCR near-misses)
- Result tag: `expiry_source = 'sadc'`

---

### Step 3 — Keyword Proximity

If SADC finds nothing:
- **`find_fuzzy_keywords_and_spans()`** fuzzy-matches against keywords like `EXPIRY DATE`, `VALID UNTIL`, `EXPIRES` using `difflib.get_close_matches()` (0.6–0.7 cutoff)
- **`dates_near_keywords()`** collects dates within **200 characters** of a keyword
- Selection priority:
  1. Nearby dates → take **max** (`expiry_source = 'keyword'`)
  2. All future dates → take **max** (`expiry_source = 'latest_future'`)
  3. All dates → take **max** (`expiry_source = 'fallback'`)

If Tesseract finds nothing conclusive, **EasyOCR** runs as Step 4 with the same logic on neural-network OCR output.

---

## What Makes Tesseract Different From EasyOCR

| Aspect | Tesseract | EasyOCR |
|---|---|---|
| Approach | Traditional / classical OCR | Deep learning (CRNN + PyTorch) |
| Speed | ~1–3s per pass on CPU | ~5–15s per pass on CPU |
| GPU usage | CPU-only | GPU-accelerated (via PyTorch/CUDA) |
| Best for | Clean, well-lit, high-contrast images | Blurry, skewed, uneven lighting |
| Preprocessing | Contrast + sharpness boost | Adaptive thresholding |
| Error correction | Rule-based (`_fix_common_ocr_errors`) | Confidence threshold (0.35 cutoff) |

**Why Tesseract runs first:** it's fast and accurate enough on clean licence photos. EasyOCR is only worth the extra cost when Tesseract returns inconclusive — a well-lit licence photo from a phone rarely needs it.

---

## Previous Modules / Architecture Evolution

The system has gone through several OCR approaches before the current implementation:

### 1. Original: Colab-Only Cloud (gemini-1.5-flash via notebook)
- A Jupyter notebook ran a Flask server backed by Gemini on Google Colab
- Django POSTed licence images to the notebook over an ngrok/cloudflared tunnel
- Tunnel URL had to be manually copied and pasted into `.env` every session
- Sessions would drop, GPU cold starts took 45–120 seconds
- Evidence: the module is still named `colab_ocr_client.py`, management commands still named `warm_colab` and `check_colab_connection`

### 2. Tunnel Provider Experiments
Multiple tunnel providers were tried (logs preserved in `.run_logs/`):
- **cloudflared** (`*.trycloudflare.com`) — became the default
- **localtunnel** (`*.loca.lt`) — unstable, frequent 502s
- **serveo.net** — SSH-based tunnel, also tried

### 3. Kaggle Notebook Server (v2 rewrite)
`kaggle_ocr_server.ipynb` — a rewrite of the Colab notebook fixing:
- Daemon-thread server death (waitress dying 3s after cell completion)
- cloudflared install fragility
- No visibility into failures

### 4. Direct Gemini API (current primary cloud)
- Replaced the tunnel entirely with `google-generativeai` SDK
- Calls Gemini directly — no notebook, no tunnel, no cold start
- `GEMINI_API_KEY` in `.env` replaces `COLAB_OCR_URL` + `COLAB_OCR_SECRET`
- Model evolved: `gemini-1.5-flash` → `gemini-2.5-flash` → `gemini-3.8-flash`

### 5. Hugging Face Inference API (cloud backup)
- Added as a second cloud option behind Gemini
- Uses the Qwen2-VL-7B vision-language model via `HF_TOKEN`
- DNS-blocked on the current network (`api-inference.huggingface.co` unresolvable)
- The client detects DNS failures immediately and falls through to local OCR without waiting

### 6. Multi-Mode Dispatcher (current architecture)
The pipeline now has a priority order across **6 backends**:

```
① Tunnel (Colab/Kaggle) — if COLAB_OCR_URL is set
② AWS Textract          — if AWS credentials are set
③ Azure AI Vision       — if Azure key is set
④ Gemini API            — if GEMINI_API_KEY is set  ← active
⑤ Hugging Face          — if HF_TOKEN is set        ← active (DNS-blocked)
⑥ Local OCR             — Tesseract → EasyOCR       ← fallback
```

If all cloud backends fail, local OCR runs automatically in the same request — no second click needed.

---

## The Cloud Failure Caching Fix

A problem was observed where opening a claim caused the browser to appear to finish loading without redirecting — then a second click showed cloud errors in the logs. The root cause:

- Each of 3 licence images re-probed both dead cloud backends before falling to local OCR
- Gemini quota exceeded (429) + Hugging Face DNS blocked = 6 slow failed attempts per claim open
- Total latency exceeded browser timeout on first click

**Fix applied to `colab_ocr_client.py`:**
1. **Overall 15s cloud timeout** — if all cloud backends together take longer than 15 seconds, bail out and go local immediately
2. **60s failure cache** — after all backends fail, the next image (and next page load within 60s) skips cloud entirely
3. **DNS dead-marking** — when Hugging Face fails with DNS error, its hostname is marked dead so subsequent calls skip it instantly
4. **Gemini 429 dead-marking** — rate-limited Gemini is marked unavailable for 90s so it isn't retried

**Result:** Image 1 fails cloud in ~1–2s → local Tesseract in ~1–2s. Images 2 & 3 skip cloud instantly → local Tesseract ~1–2s each. All 3 images processed in ~5–8 seconds, in one request, one click.

---

## HEIC / All Image Format Support

### The Problem
iPhones and modern Android devices save photos as `.heic` (High Efficiency Image Container). The system previously blocked HEIC uploads and could not decode them for OCR or damage detection.

### The Fix (3 layers)

**1. `pillow-heif` installed** — Python library that teaches Pillow to decode HEIC/HEIF files:
```
pillow-heif==1.8.1
pi-heif==1.4.0
```

**2. HEIF opener registered in `apps.py`** — called once at Django startup:
```python
from pillow_heif import register_heif_opener
register_heif_opener()
```
After this, `PIL.Image.open("photo.heic")` works exactly like opening a JPEG — no special handling needed anywhere in the OCR, damage detection, or ELA pipelines.

**3. `FileExtensionValidator` updated across all image fields in `models.py`** — every licence, accident, and registration image field now accepts:

| Format | Extension |
|---|---|
| JPEG | `jpg`, `jpeg` |
| PNG | `png` |
| GIF | `gif` |
| HEIC / HEIF (iPhone/Android) | `heic`, `heif` |
| WebP | `webp` |
| BMP | `bmp` |
| TIFF | `tiff`, `tif` |
| PDF (document fields only) | `pdf` |

**Migrations applied:** two migrations were created and run to persist the validator changes.

**HTML upload inputs** already used `accept="image/*"` — no frontend changes needed. The browser allows all image types and the server now accepts and processes all of them.

### Verified Pipeline
A synthetic HEIC image was run through the full pipeline end-to-end:
- ✅ Upload accepted
- ✅ PIL opens it after `register_heif_opener()`
- ✅ Tesseract preprocesses and OCRs it
- ✅ ELA (Error Level Analysis) processes it
- ✅ Damage detection (YOLO) processes it
- ✅ EXIF metadata extracted
- ✅ Django system check: 0 issues

---

## Current Active Configuration (`.env`)

| Variable | Value | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | set | Primary cloud OCR |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Model used |
| `HF_TOKEN` | set | Backup cloud OCR (DNS-blocked, falls through to local) |
| `_LOCAL_OCR_ENABLED` | `True` | Tesseract + EasyOCR fallback active |

---

## Summary

The licence expiry detection now works fully automatically across all conditions:

- **Cloud available** → Gemini reads the licence in 1–5s, most accurate result, badge shows "Google Gemini API"
- **Cloud quota exceeded / DNS blocked** → detected in <2s, falls to Tesseract immediately, badge shows "Tesseract OCR (local)" or "EasyOCR (local)"
- **Any image format** → JPEG, PNG, HEIC, WebP, TIFF, BMP all accepted and processed identically
- **Reviewer visibility** → the badge on the Driver's Licence card tells exactly which backend produced the result
