import datetime
import re
import difflib
from PIL import Image

# ---------------------------------------------------------------------------
# OCR pipeline for driver's licence expiry detection.
#
# Strategy (in order):
#   1. Tesseract on the full image, then (only if that alone isn't enough)
#      a wide right-column crop — fast (~1-3s per pass)
#   2. SADC layout pattern — look for date immediately after "4b" field
#      label, which is the RTSA/SADC standard field code for "Date of
#      expiry"
#   3. Keyword proximity — look for a date near an expiry-related keyword
#   4. EasyOCR fallback — only triggered when Tesseract returns inconclusive.
#      Tried region-by-region (bottom-half, then right-column, then full
#      image), stopping as soon as one region already gives a usable
#      result, since each EasyOCR pass is the slowest step in the whole
#      pipeline (~5-15s after first warm-up on CPU).
# ---------------------------------------------------------------------------

# Kill-switch for local OCR (Tesseract + EasyOCR) fallback.
# Set True when the user says to re-enable the local pipeline.
# When False: only cloud modes (Colab / Kaggle tunnel, Textract, Azure,
# Hugging Face, Gemini) are attempted; if none give a conclusive result
# the function returns None so the caller displays 'analysis unavailable'.
_LOCAL_OCR_ENABLED = False

TARGET_KEYWORDS = [
    "EXPIRY DATE",
    "EXPIRATION DATE",
    "EXP DATE",
    "EXP. DATE",
    "DATE OF EXPIRY",
    "DATE OF EXPIRATION",
    "EXPIRY",
    "EXPIRATION",
    "EXPIRES ON",
    "EXPIRES",
    "VALID UNTIL",
    "VALID THROUGH",
    "VALID THRU",
    "VALID TO",
]

# SADC/RTSA licence field codes that precede the expiry date
SADC_EXPIRY_LABELS = re.compile(
    r'4[Bb]\.?\s*(?:DATE\s+OF\s+EXPIR[YI]\s*)?',
    re.IGNORECASE
)

# SADC/RTSA licence field codes that precede the issue date (field 4a)
SADC_ISSUE_LABELS = re.compile(
    r'4[Aa]\.?\s*(?:DATE\s+OF\s+ISSUE\s*)?',
    re.IGNORECASE
)

DATE_PATTERNS = [
    # YYYY-MM-DD or YYYY/MM/DD or YYYY.MM.DD
    re.compile(r'\b(\d{4})\s*[-/.1Il]?\s*(\d{2})\s*[-/.1Il]?\s*(\d{2})\b'),
    # DD-MM-YYYY or DD/MM/YYYY or DD.MM.YYYY
    re.compile(r'\b(\d{2})\s*[-/.1Il]?\s*(\d{2})\s*[-/.1Il]?\s*(\d{4})\b'),
    # DD-MM-YY or DD/MM/YY or DD.MM.YY
    re.compile(r'\b(\d{2})\s*[-/.1Il]?\s*(\d{2})\s*[-/.1Il]?\s*(\d{2})\b'),
    # DD Mon YYYY e.g. 12 Oct 2025
    re.compile(
        r'\b(\d{1,2})\s*[-/.1Il]?\s*(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)'
        r'[A-Z]*\s*[-/.1Il]?\s*(\d{2,4})\b',
        re.IGNORECASE
    ),
]

# EasyOCR reader cache (loaded lazily, only when needed as fallback)
_EASYOCR_READER = None


def _get_easyocr_reader():
    global _EASYOCR_READER
    if _EASYOCR_READER is None:
        import easyocr
        import torch
        use_gpu = torch.cuda.is_available()
        _EASYOCR_READER = easyocr.Reader(['en'], gpu=use_gpu)
    return _EASYOCR_READER


def _cap_image_size(image: Image.Image, max_dim: int = 2000) -> Image.Image:
    """
    Downscale once, immediately after opening, if the source photo is
    bigger than either OCR path will ever use (Tesseract's own cap below
    is 1600px, EasyOCR's is 2000px). Phone-camera uploads are routinely
    3000-4000px+ on the long edge; without this, every later .copy(),
    .crop() and resize across both pipelines' per-region preprocessing
    pays for that original size instead of the ~2000px anything
    downstream actually uses. This never costs accuracy: 2000px is
    already at or above what either OCR path uses internally.
    """
    w, h = image.size
    longest = max(w, h)
    if longest <= max_dim:
        return image
    scale = max_dim / longest
    return image.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)


def _preprocess(image: Image.Image) -> Image.Image:
    """Resize to safe bounds, grayscale, boost contrast and sharpness."""
    from PIL import ImageEnhance, ImageOps
    w, h = image.size
    if w < 1000:
        scale = 1000 / w
        image = image.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
    elif w > 1600:
        scale = 1600 / w
        image = image.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
    image = ImageOps.grayscale(image)
    image = ImageEnhance.Contrast(image).enhance(2.5)
    image = ImageEnhance.Sharpness(image).enhance(2.0)
    return image


def _preprocess_for_easyocr(image: Image.Image) -> Image.Image:
    """
    Enhanced preprocessing specifically for EasyOCR.
    Uses adaptive thresholding to handle uneven lighting on licence photos,
    which works far better than a fixed contrast multiplier.
    Falls back to the standard preprocess if OpenCV is unavailable.

    Denoising uses a median filter rather than fastNlMeansDenoising:
    non-local means is a bit more accurate on heavy sensor noise, but
    it's also the single slowest step in this function on a CPU-only
    host, and licence photos (a clean, close-up phone shot of a printed
    card) don't usually have the kind of noise that needs it. This now
    runs per-region rather than once, so that cost used to be paid up to
    three times per image. If you see accuracy drop on grainy/low-light
    uploads, try `cv2.medianBlur(img_np, 5)` before reaching back for
    fastNlMeansDenoising.
    """
    from PIL import ImageEnhance, ImageOps
    import numpy as np

    w, h = image.size
    # Scale up small images — EasyOCR needs at least 32px character height
    if w < 1200:
        scale = 1200 / w
        image = image.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
    elif w > 2000:
        scale = 2000 / w
        image = image.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)

    image = ImageOps.grayscale(image)

    try:
        import cv2
        img_np = np.array(image)
        # Median blur: a few ms even on modest CPUs, vs. fastNlMeansDenoising
        # which can take a meaningful fraction of a second per region.
        img_np = cv2.medianBlur(img_np, 3)
        # Adaptive threshold handles uneven lighting across the card
        img_np = cv2.adaptiveThreshold(
            img_np, 255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            blockSize=31, C=10
        )
        # Mild dilation to reconnect broken strokes
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2))
        img_np = cv2.dilate(img_np, kernel, iterations=1)
        return Image.fromarray(img_np)
    except ImportError:
        # cv2 not available — fall back to PIL-based approach
        image = ImageEnhance.Contrast(image).enhance(2.5)
        image = ImageEnhance.Sharpness(image).enhance(2.0)
        return image


def _tesseract_text(image: Image.Image) -> str:
    """Run Tesseract on a preprocessed PIL image, return uppercase text."""
    import pytesseract
    best_text = ''
    best_score = -1
    # PSM 3 only — fastest, handles most licence layouts well.
    # Only try PSM 6 if PSM 3 gives almost nothing.
    for psm in [3]:
        try:
            text = pytesseract.image_to_string(
                image, config=f'--oem 3 --psm {psm} --dpi 300', timeout=10
            ).upper()
            score = len(re.findall(r'\d{2}', text))
            if score > best_score:
                best_score = score
                best_text = text
        except Exception:
            continue

    # Only try PSM 6 if PSM 3 returned very little
    if best_score < 4:
        try:
            text = pytesseract.image_to_string(
                image, config='--oem 3 --psm 6 --dpi 300', timeout=10
            ).upper()
            score = len(re.findall(r'\d{2}', text))
            if score > best_score:
                best_text = text
                best_score = score
        except Exception:
            pass

    return best_text


def _run_tesseract(image: Image.Image) -> str:
    """
    Run Tesseract on the full image first. The right-column crop (needed
    to reliably catch the 4b field on some layouts) is only run if the
    full-image pass didn't already give us a usable expiry signal — on a
    clean, well-lit photo that's already true more often than not, saving
    a second Tesseract call.
    """
    processed = _preprocess(image.copy())
    w, h = processed.size

    full_text = _tesseract_text(processed)
    if _looks_conclusive(full_text):
        return full_text

    right_text = _tesseract_text(processed.crop((w // 3, 0, w, h)))

    # Use whichever has more digit content, always append right for 4b coverage
    def score(t):
        return len(re.findall(r'\d{2}', t))

    best = full_text if score(full_text) >= score(right_text) else right_text
    return best + '\n' + right_text


def _easyocr_text(image: Image.Image) -> str:
    """
    Run EasyOCR on a PIL image and return uppercase text.

    Speed strategy: EasyOCR's neural-net inference is the single most
    expensive step in the whole pipeline, so instead of always running it
    on three overlapping regions (full image, bottom half, right column)
    we run it on ONE region at a time — cheapest/most-likely first — and
    only escalate to the next region if the previous one didn't already
    give us something usable (an SADC 4b date, or an expiry keyword with
    a nearby date). On a normal, well-photographed licence this means a
    single EasyOCR pass instead of three. In the worst case (nothing
    usable anywhere) it still tries all three regions and combines them,
    exactly as before — so accuracy on hard images is unchanged.

    Order tried:
      1. Bottom-half crop  — where expiry dates live on SADC/Zambian licences
      2. Right-column crop — where the 4b field label sits on RTSA licences
      3. Full image        — last-resort catch-all

    Each region still uses the enhanced adaptive-threshold preprocessor,
    confidence filtering, and spatial (top-to-bottom, left-to-right)
    ordering as before.
    """
    import numpy as np
    reader = _get_easyocr_reader()
    CONFIDENCE_THRESHOLD = 0.35

    def _run_on_region(pil_img: Image.Image) -> list:
        """Run EasyOCR on one region, return list of (bbox, text, conf) tuples."""
        processed = _preprocess_for_easyocr(pil_img.copy())
        img_np = np.array(processed)
        try:
            return reader.readtext(
                img_np,
                detail=1,
                paragraph=False,
                width_ths=0.7,
                ycenter_ths=0.5,
                decoder='greedy',
            )
        except Exception:
            return []

    def _results_to_text(results: list, y_offset: int = 0) -> list:
        """
        Filter by confidence, and return list of (y_centre, x_centre, text)
        for merge-sorting.
        """
        items = []
        for bbox, text, conf in results:
            if conf < CONFIDENCE_THRESHOLD:
                continue
            # bbox is [[x1,y1],[x2,y1],[x2,y2],[x1,y2]]
            ys = [pt[1] for pt in bbox]
            xs = [pt[0] for pt in bbox]
            y_centre = sum(ys) / 4 + y_offset
            x_centre = sum(xs) / 4
            items.append((y_centre, x_centre, text.strip()))
        return items

    def _combine(item_lists) -> str:
        # Merge and sort by (y, x) so text flows naturally
        all_items = [it for lst in item_lists for it in lst]
        all_items.sort(key=lambda t: (round(t[0] / 20) * 20, t[1]))  # ~20px row buckets
        return ' '.join(t[2] for t in all_items).upper()

    w, h = image.size
    collected = []

    # ── Pass 1: bottom-half crop (expiry dates live here on SADC/Zambian
    #    licences) — tried first since it's empirically the strongest signal
    bottom_crop = image.crop((0, h // 2, w, h))
    collected.append(_results_to_text(_run_on_region(bottom_crop), y_offset=h // 2))
    combined = _combine(collected)
    if _looks_conclusive(combined):
        return combined

    # ── Pass 2: right-column crop (4b field on RTSA licences) ────────────
    right_crop = image.crop((w // 2, 0, w, h))
    collected.append(_results_to_text(_run_on_region(right_crop), y_offset=0))
    combined = _combine(collected)
    if _looks_conclusive(combined):
        return combined

    # ── Pass 3: full image — last resort, only paid for when the two
    #    targeted crops above didn't already give us something usable ───
    collected.append(_results_to_text(_run_on_region(image), y_offset=0))
    return _combine(collected)


def _fix_common_ocr_errors(text: str) -> str:
    """
    Fix the most common Tesseract/EasyOCR misreads on SADC driver's licences.
    Applied in order so each fix builds on the previous.
    """
    # 0. Collapse spaced digits — EasyOCR often outputs '2 0 2 5' instead of '2025'
    #    Only collapse when ALL tokens between spaces are single digits (pure digit runs)
    text = re.sub(r'\b(\d) (\d) (\d) (\d)\b', r'\1\2\3\4', text)   # 4-digit years
    text = re.sub(r'\b(\d) (\d)\b', r'\1\2', text)                   # 2-digit groups

    # 1. Special characters often misread in date regions
    text = re.sub(r'[¢é«»°]', '2', text)

    # 2. 'O' / 'o' → '0' in date contexts
    text = re.sub(r'\bO(\d)', r'0\1', text)
    text = re.sub(r'(?<=/)[Oo](?=\d)', '0', text)
    text = re.sub(r'(?<=\d)[Oo](?=[\d/\-])', '0', text)
    text = re.sub(r'(?<=[\d/\-])[Oo](?=\d)', '0', text)

    # 3. 'I' / 'l' → '1' between digits
    text = re.sub(r'(?<=\d)[Il](?=\d)', '1', text)

    # 4. 'S' → '5' between digits
    text = re.sub(r'(?<=\d)S(?=\d)', '5', text)

    # 5. 'A' in year — try '2' then '4', pick whichever gives a plausible year
    def fix_a_in_year(m):
        before, after = m.group(1), m.group(2)
        for sub in ('2', '4', '0'):
            candidate = before + sub + after
            try:
                y = int(candidate[-4:]) if len(candidate) >= 4 else 0
                if 2000 <= y <= 2040:
                    return before + sub + after
            except Exception:
                pass
        return before + '2' + after
    text = re.sub(r'(\d)A(\d)', fix_a_in_year, text)

    # 6. Day starting with 4 instead of 1 (e.g. 43/11/2026 → 13/11/2026)
    def fix_day(m):
        day, rest = m.group(1), m.group(2)
        day_int = int(day)
        if 40 < day_int <= 49:
            return str(day_int - 30) + rest
        return day + rest
    text = re.sub(r'\b(4\d)([-/]\d{2}[-/]\d{2,4})', fix_day, text)

    # 7. '8' misread instead of '6' in the last digit of a year.
    # Zambian RTSA licences are valid for exactly 5 years.
    # If the text contains an issue date (4a) and an expiry date (4b),
    # and expiry_year == issue_year + 7 (which would only happen if 6→8),
    # correct the expiry year by subtracting 2.
    def fix_6_8_in_year(m):
        """If year ends in 8 but issue year + 5 would give a year ending in 6, correct it."""
        year_str = m.group(0)
        year = int(year_str)
        # Only correct years in the plausible RTSA expiry range (2020-2040)
        if 2020 <= year <= 2040 and year_str.endswith('8'):
            corrected = year - 2
            # Check if corrected year is plausible (still in future or recent past)
            if 2020 <= corrected <= 2040:
                # Look for an issue date in the text that is 5 years before corrected
                issue_pattern = re.compile(
                    r'\b\d{2}[-/]\d{2}[-/](' + str(corrected - 5) + r')\b'
                )
                if issue_pattern.search(text):
                    return str(corrected)
        return year_str
    text = re.sub(r'\b20[2-3]\d\b', fix_6_8_in_year, text)

    # 8. Strip stray non-alphanumeric prefix from date tokens
    text = re.sub(r'[^\w\s/\-](\d{2}[-/]\d{2}[-/]\d{2,4})', r'\1', text)

    # 9. Missing separator — '01072025' → '01/07/2025'
    text = re.sub(r'\b(\d{2})(\d{2})(\d{4})\b', r'\1/\2/\3', text)

    return text


def _sadc_layout_date(text: str) -> datetime.date | None:
    """
    SADC/RTSA licences print the expiry date immediately after
    the '4b' field label. Find that label and extract the first valid date
    that follows within 120 characters (widened to handle EasyOCR spacing).
    """
    for m in SADC_EXPIRY_LABELS.finditer(text):
        snippet = text[m.end(): m.end() + 120]
        dates = locate_date_matches(snippet)
        if dates:
            return max(d['date'] for d in dates)
    return None


def _sadc_issue_date(text: str) -> datetime.date | None:
    """
    SADC/RTSA licences print the issue date immediately after
    the '4a' field label. Extract the first valid past date that follows.
    """
    today = datetime.date.today()
    for m in SADC_ISSUE_LABELS.finditer(text):
        snippet = text[m.end(): m.end() + 120]
        dates = locate_date_matches(snippet)
        # Issue date must be in the past
        past_dates = [d['date'] for d in dates if d['date'] < today]
        if past_dates:
            return min(past_dates)  # earliest past date = issue date
    return None


# Keep get_reader() so existing call sites don't crash.
def get_reader():
    return None


def find_fuzzy_keywords_and_spans(text):
    """Find expiry keywords using fuzzy matching to tolerate OCR typos."""
    found_keywords = []
    found_spans = []
    word_matches = list(re.finditer(r'\S+', text))

    for n in (1, 2, 3):
        for i in range(len(word_matches) - n + 1):
            window = word_matches[i:i + n]
            phrase = text[window[0].start():window[-1].end()]
            cutoff = 0.6 if len(phrase) <= 4 else 0.7
            matches = difflib.get_close_matches(phrase, TARGET_KEYWORDS, n=1, cutoff=cutoff)
            if matches:
                span = (window[0].start(), window[-1].end())
                overlap = any(
                    not (span[1] <= es[0] or span[0] >= es[1])
                    for es in found_spans
                )
                if not overlap:
                    found_keywords.append(matches[0])
                    found_spans.append(span)

    return found_keywords, found_spans


def locate_date_matches(text):
    """Find all plausible dates in the given text."""
    date_matches = []
    month_map = {
        'JAN': 1, 'FEB': 2, 'MAR': 3, 'APR': 4, 'MAY': 5, 'JUN': 6,
        'JUL': 7, 'AUG': 8, 'SEP': 9, 'OCT': 10, 'NOV': 11, 'DEC': 12,
    }
    for pattern in DATE_PATTERNS:
        for match in pattern.finditer(text):
            parts = match.groups()
            try:
                if len(parts) == 3:
                    p1, p2, p3 = parts
                    if p2.upper() in month_map:
                        day, month, year = int(p1), month_map[p2.upper()], int(p3)
                        if year < 100:
                            year += 2000
                    elif len(p1) == 4:
                        year, month, day = int(p1), int(p2), int(p3)
                    elif len(p3) == 4:
                        day, month, year = int(p1), int(p2), int(p3)
                    elif len(p3) == 2:
                        day, month, year = int(p1), int(p2), int(p3) + 2000
                        # Reject 2-digit years that produce implausible
                        # licence dates (e.g. 64 → 2064). Driver's licences
                        # are valid for at most ~10 years, so cap at 2040.
                        if year > 2040:
                            continue
                    else:
                        continue
                    if 1900 <= year <= 2050:
                        date_matches.append({
                            'date': datetime.date(year, month, day),
                            'span': match.span(),
                            'text': match.group(0),
                        })
            except ValueError:
                pass
    return date_matches


def extract_dates(text):
    """Legacy helper."""
    return [d['date'] for d in locate_date_matches(text)]


def dates_near_keywords(text, keyword_spans, date_matches, max_distance=200):
    candidates = []
    for kw_start, kw_end in keyword_spans:
        for dm in date_matches:
            ds, de = dm['span']
            if abs(ds - kw_end) <= max_distance or abs(de - kw_start) <= max_distance:
                candidates.append(dm['date'])
    return candidates


def _looks_conclusive(text: str) -> bool:
    """
    Cheap (pure-regex, no OCR) check used to decide whether an OCR pass
    already gives us enough to stop early: either a date sitting right
    after the SADC '4b' field label, or an expiry keyword with a date
    near it. Mirrors the real detection logic in validate_license_expiry,
    so an early exit here means that function would have succeeded too —
    this never trades away accuracy, it only skips OCR passes whose
    result we can already predict won't be needed.
    """
    if not text:
        return False
    fixed = _fix_common_ocr_errors(text)
    if _sadc_layout_date(fixed):
        return True
    keywords, spans = find_fuzzy_keywords_and_spans(fixed)
    if keywords:
        dates = locate_date_matches(fixed)
        if dates_near_keywords(fixed, spans, dates):
            return True
    return False


def _build_result(expiry_date, expiry_source, keywords_found, all_dates, today, issue_date=None):
    """Build the standard result dict from a confirmed expiry date."""
    # Map internal expiry_source to the specific ocr_source tag the
    # template badge system uses.  Anything running before Step 4
    # is Tesseract; anything in Step 4 is EasyOCR.
    if expiry_source == 'easyocr':
        specific_source = 'local_easyocr'
    elif expiry_source in ('sadc', 'keyword', 'latest_future', 'fallback'):
        specific_source = 'local_tesseract'
    else:
        specific_source = 'local'
    if expiry_date < today:
        return {
            'is_valid': False,
            'status': 'failed',
            'message': f"OCR Verification Failed: Driver's Licence expired on {expiry_date.strftime('%Y-%m-%d')}.",
            'keywords_found': list(dict.fromkeys(keywords_found)),
            'expiry_date': expiry_date,
            'issue_date': issue_date,
            'found_dates': [d.strftime('%Y-%m-%d') for d in all_dates],
            'ocr_source': specific_source,
        }
    source_msgs = {
        'keyword':       f"OCR Verification Passed: expiry date {expiry_date.strftime('%Y-%m-%d')} is valid.",
        'sadc':          f"OCR Verification Passed: expiry date {expiry_date.strftime('%Y-%m-%d')} detected via SADC field label (4b).",
        'latest_future': f"OCR Verification Passed: expiry keywords found. Latest future date ({expiry_date.strftime('%Y-%m-%d')}) used.",
        'fallback':      f"OCR Verification Passed: latest detected date {expiry_date.strftime('%Y-%m-%d')} used as fallback.",
        'easyocr':       f"OCR Verification Passed (EasyOCR): expiry date {expiry_date.strftime('%Y-%m-%d')} is valid.",
    }
    return {
        'is_valid': True,
        'status': 'passed',
        'message': source_msgs.get(expiry_source, source_msgs['keyword']),
        'keywords_found': list(dict.fromkeys(keywords_found)),
        'expiry_date': expiry_date,
        'issue_date': issue_date,
        'found_dates': [d.strftime('%Y-%m-%d') for d in all_dates],
        'ocr_source': specific_source,
    }


def validate_license_expiry(image_file):
    """
    Determine whether a driver's licence image shows a valid expiry date.

    Pipeline:
      0. Google Colab / Gemini (if COLAB_OCR_URL is configured) — default
      1. Tesseract on full image + cropped regions          (local fallback)
      2. SADC layout pattern (4b field label)
      3. Keyword proximity matching
      4. EasyOCR fallback (only when Tesseract is inconclusive)

    Returns a dict: is_valid, status, message, keywords_found,
                    expiry_date, found_dates, ocr_source.
    """
    # ── Step 0: Colab / Gemini (primary, skipped silently if not configured) ──
    try:
        from .colab_ocr_client import is_configured, call_colab_ocr
        if is_configured():
            if hasattr(image_file, 'seek'):
                image_file.seek(0)
            colab_result = call_colab_ocr(image_file)
            if colab_result and colab_result.get('status') in ('passed', 'failed'):
                return colab_result   # conclusive — no need for local OCR
            # inconclusive or None → fall through
    except Exception:
        pass  # import error or unexpected crash — always fall through

    # ── Local OCR kill-switch ─────────────────────────────────────────────
    # If _LOCAL_OCR_ENABLED is False, don't run Tesseract / EasyOCR at all.
    # The user will set this back to True when they want local detection back.
    if not _LOCAL_OCR_ENABLED:
        return None

    # Reset file pointer for local pipeline
    try:
        if hasattr(image_file, 'seek'):
            image_file.seek(0)
    except Exception:
        pass

    try:
        if hasattr(image_file, 'seek'):
            image_file.seek(0)

        image = Image.open(image_file).convert('RGB')
        image = _cap_image_size(image)
        today = datetime.date.today()

        # ── Step 1: Tesseract (full + cropped) ────────────────────────────
        raw_text  = _run_tesseract(image)
        full_text = _fix_common_ocr_errors(raw_text)

        keywords_found, keyword_spans = find_fuzzy_keywords_and_spans(full_text)
        date_matches = locate_date_matches(full_text)
        all_dates    = [dm['date'] for dm in date_matches]

        expiry_date   = None
        expiry_source = None

        # ── Step 2: SADC layout pattern (4b label) ────────────────────────
        sadc_date = _sadc_layout_date(full_text)
        sadc_issue = _sadc_issue_date(full_text)
        if sadc_date:
            expiry_date   = sadc_date
            expiry_source = 'sadc'

        # ── Step 3: Keyword proximity ─────────────────────────────────────
        if not expiry_date and keywords_found:
            nearby = dates_near_keywords(full_text, keyword_spans, date_matches)
            if nearby:
                expiry_date   = max(nearby)
                expiry_source = 'keyword'
            else:
                future_dates = [d for d in all_dates if d > today]
                if future_dates:
                    expiry_date   = max(future_dates)
                    expiry_source = 'latest_future'
                elif all_dates:
                    expiry_date   = max(all_dates)
                    expiry_source = 'fallback'

        if expiry_date:
            return _build_result(expiry_date, expiry_source, keywords_found, all_dates, today, issue_date=sadc_issue)

        # ── Step 4: EasyOCR fallback ──────────────────────────────────────
        # Runs whenever Tesseract failed to find an expiry date — either
        # because it read too little text, or because it read text but
        # couldn't locate an expiry keyword/date.
        try:
            if hasattr(image_file, 'seek'):
                image_file.seek(0)
            easyocr_text  = _easyocr_text(image)
            easyocr_fixed = _fix_common_ocr_errors(easyocr_text)

            kw_e, spans_e   = find_fuzzy_keywords_and_spans(easyocr_fixed)
            dm_e             = locate_date_matches(easyocr_fixed)
            all_dates_e      = [d['date'] for d in dm_e]

            # SADC pattern on EasyOCR text
            sadc_e = _sadc_layout_date(easyocr_fixed)
            if sadc_e:
                return _build_result(sadc_e, 'easyocr', kw_e, all_dates_e, today)

            if kw_e:
                nearby_e = dates_near_keywords(easyocr_fixed, spans_e, dm_e)
                if nearby_e:
                    return _build_result(max(nearby_e), 'easyocr', kw_e, all_dates_e, today)
                future_e = [d for d in all_dates_e if d > today]
                if future_e:
                    return _build_result(max(future_e), 'easyocr', kw_e, all_dates_e, today)
                if all_dates_e:
                    return _build_result(max(all_dates_e), 'easyocr', kw_e, all_dates_e, today)

            if all_dates_e:
                return {
                    'is_valid': True,
                    'status': 'inconclusive',
                    'message': 'OCR Verification Inconclusive: no expiry keyword found (EasyOCR). Manual review recommended.',
                    'keywords_found': [],
                    'expiry_date': None,
                    'found_dates': [d.strftime('%Y-%m-%d') for d in all_dates_e],
                    'ocr_source': 'local_easyocr',
                }
        except Exception:
            pass  # EasyOCR not available or failed — fall through

        # ── No result from any strategy ───────────────────────────────────
        if keywords_found:
            return {
                'is_valid': False,
                'status': 'failed',
                'message': 'OCR Verification Incomplete: expiry keywords found but no date could be located.',
                'keywords_found': list(dict.fromkeys(keywords_found)),
                'expiry_date': None,
                'found_dates': [d.strftime('%Y-%m-%d') for d in all_dates],
                'ocr_source': 'local_tesseract',
            }

        if all_dates:
            return {
                'is_valid': True,
                'status': 'inconclusive',
                'message': 'OCR Verification Inconclusive: no expiry keyword found. Manual review recommended.',
                'keywords_found': [],
                'expiry_date': None,
                'found_dates': [d.strftime('%Y-%m-%d') for d in all_dates],
                'ocr_source': 'local_tesseract',
            }

        return {
            'is_valid': True,
            'status': 'inconclusive',
            'message': 'OCR Verification Inconclusive: no expiry keywords or dates detected.',
            'keywords_found': [],
            'expiry_date': None,
            'found_dates': [],
            'ocr_source': 'local_tesseract',
        }

    except Exception as e:
        return {
            'is_valid': True,
            'status': 'inconclusive',
            'message': f'OCR error occurred. Manual review recommended. ({e})',
            'keywords_found': [],
            'expiry_date': None,
            'found_dates': [],
            'ocr_source': 'local',
        }