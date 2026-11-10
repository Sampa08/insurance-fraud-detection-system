import re
import urllib.request
import urllib.parse
import json
import hashlib

try:
    from django.core.cache import cache as _django_cache
    _CACHE_AVAILABLE = True
except Exception:
    _CACHE_AVAILABLE = False

# ---------------------------------------------------------------------------
# Offline fallback — Zambian towns/cities used when Nominatim is unavailable
# Extended to include Lusaka suburbs and Copperbelt suburbs that were missing.
# ---------------------------------------------------------------------------
ZAMBIAN_TOWNS = [
    'lusaka', 'kitwe', 'ndola', 'kabwe', 'chingola', 'mufulira', 'livingstone',
    'luanshya', 'kasama', 'chipata', 'solwezi', 'choma', 'mansa', 'mazabuka',
    'kafue', 'mongu', 'mpika', 'nchelenge', 'samfya', 'monze', 'chinsali',
    'sesheke', 'petauke', 'kapiri mposhi', 'senanga', 'kalulushi', 'lufwanyama',
    'chililabombwe', 'chambishi', 'chongwe', 'mumbwa', 'isoka', 'nakonde',
    'siavonga', 'chirundu', 'mufumbwe', 'mwinilunga', 'zambezi', 'lukulu',
    'limulunga', 'kaoma', 'itezhi-tezhi', 'namwala', 'gwembe', 'sinazongwe',
    'chikankata', 'pemba', 'nyimba', 'lundazi', 'katete', 'chadiza', 'vubwi',
    'mwense', 'milenge', 'kawambwa', 'chienge', 'mporokoso', 'mbala',
    'mpulungu', 'senga hill', 'mungwi', 'kaputa', 'luwingu', 'chifunabuli',
    # Lusaka suburbs — added (were missing from original list)
    'makeni', 'woodlands', 'emmasdale', 'kabulonga', 'chelstone', 'matero',
    'chilenje', 'rhodes park', 'longacres', 'roma', 'ibex hill', 'olympia',
    'chaisa', 'chawama', 'george', 'mtendere', 'chunga', 'misisi', 'kalingalinga',
    'lilayi', 'meanwood', 'avondale', 'northmead', 'showgrounds',
    # Copperbelt suburbs — added (were missing from original list)
    'riverside', 'parklands', 'wusakile', 'mindolo', 'nkana',
]

# ---------------------------------------------------------------------------
# OpenStreetMap / Nominatim geocoding helpers
# Scoped to Zambia (countrycodes=zm) to avoid false matches.
# Results are cached in Django's cache for 7 days.
# ---------------------------------------------------------------------------
_NOMINATIM_URL  = 'https://nominatim.openstreetmap.org/search'
_NOMINATIM_ZOOM = 10   # city/town level
_CACHE_TTL      = 7 * 24 * 3600   # 7 days


def _cache_get(key):
    if _CACHE_AVAILABLE:
        try:
            return _django_cache.get(key)
        except Exception:
            pass
    return None


def _cache_set(key, value):
    if _CACHE_AVAILABLE:
        try:
            _django_cache.set(key, value, _CACHE_TTL)
        except Exception:
            pass


def _nominatim_lookup(query: str) -> dict | None:
    """
    Query Nominatim for a place name scoped to Zambia.
    Returns the best result dict or None if nothing found / API is down.
    Results are cached so each unique query only hits the network once.
    """
    q = query.strip().lower()
    if not q or len(q) < 3:
        return None

    cache_key = 'nominatim_zm_' + hashlib.md5(q.encode()).hexdigest()
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached if cached else None

    params = urllib.parse.urlencode({
        'q':              query,
        'countrycodes':   'zm',
        'format':         'json',
        'limit':          1,
        'addressdetails': 1,
        'zoom':           _NOMINATIM_ZOOM,
    })
    url = f'{_NOMINATIM_URL}?{params}'
    try:
        req = urllib.request.Request(
            url,
            headers={'User-Agent': 'InsuranceFraudDetectionSystem/2.0 (contact@example.com)'}
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            results = json.loads(resp.read().decode())
        if results:
            best = results[0]
            _cache_set(cache_key, best)
            return best
    except Exception:
        pass

    _cache_set(cache_key, {})
    return None


def _extract_osm_place_info(result: dict) -> dict:
    """
    Pull useful fields out of a Nominatim result dict.
    Returns dict with keys: display_name, town, suburb, road, lat, lon.
    """
    addr = result.get('address', {})
    town = (
        addr.get('city') or addr.get('town') or addr.get('village') or
        addr.get('municipality') or addr.get('county') or ''
    )
    suburb = addr.get('suburb') or addr.get('neighbourhood') or addr.get('quarter') or ''
    road   = addr.get('road') or addr.get('pedestrian') or addr.get('path') or ''
    return {
        'display_name': result.get('display_name', ''),
        'town':   town,
        'suburb': suburb,
        'road':   road,
        'lat':    result.get('lat'),
        'lon':    result.get('lon'),
    }


def _candidate_phrases(text: str) -> list[str]:
    """
    Extract candidate place-name phrases from narrative text.
    These are passed to Nominatim to verify whether they are real locations.

    FIX: Added NON_LOCATION_WORDS filter to prevent vehicle makes, person
    titles, and company words from being sent to OSM as location candidates.
    This stops false hits like 'Toyota' or 'Insurance Company' matching a
    Zambian place name.
    """
    # Words that look like proper nouns but are never location names
    NON_LOCATION_WORDS = {
        'toyota', 'honda', 'nissan', 'mazda', 'ford', 'bmw', 'mercedes', 'audi',
        'volkswagen', 'hyundai', 'kia', 'mitsubishi', 'subaru', 'isuzu', 'suzuki',
        'corolla', 'hilux', 'fortuner', 'prado', 'vitz', 'demio', 'harrier',
        'mr', 'mrs', 'ms', 'dr', 'prof', 'insurance', 'company', 'limited', 'ltd',
    }

    candidates = set()

    # 1. Capitalized proper-noun phrases (2–4 tokens), skipping known non-location words
    for m in re.finditer(r'\b([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+){0,3})\b', text):
        phrase = m.group(1).strip()
        first_word = phrase.split()[0].lower()
        if len(phrase) > 3 and first_word not in NON_LOCATION_WORDS:
            candidates.add(phrase)

    # 2. Phrases after location prepositions
    #    FIX: Made case-insensitive to catch lowercase location names in
    #    informal narratives e.g. "near chaisa", "along kafue road"
    prep_pattern = re.compile(
        r'\b(?:in|at|near|around|along|from|on|opposite|past|through|towards?)\s+'
        r'([A-Za-z][a-zA-Z\s]{2,30}?)(?=\s+(?:road|street|avenue|way|highway|drive|lane|'
        r'junction|roundabout|intersection|and|,|\.|when|where|while|the\b|a\b)|\s*[,.]|$)',
        re.IGNORECASE
    )
    for m in prep_pattern.finditer(text):
        phrase = m.group(1).strip().rstrip(',.')
        first_word = phrase.split()[0].lower()
        if len(phrase) > 3 and first_word not in NON_LOCATION_WORDS:
            candidates.add(phrase)

    # 3. Road-type phrases
    road_pattern = re.compile(
        r'\b([A-Za-z][a-zA-Z\s]{1,30}\s+(?:Road|Rd|Avenue|Ave|Street|St|Way|Highway|'
        r'Drive|Lane|Boulevard|Expressway|Bypass|Junction))\b',
        re.IGNORECASE
    )
    for m in road_pattern.finditer(text):
        candidates.add(m.group(1).strip())

    # Deduplicate — remove shorter phrases contained in longer ones
    sorted_candidates = sorted(candidates, key=len, reverse=True)
    deduped = []
    for phrase in sorted_candidates:
        if not any(phrase.lower() in longer.lower() for longer in deduped):
            deduped.append(phrase)

    return deduped[:12]


# ---------------------------------------------------------------------------
# DAMAGE_DETECTION_CANONICAL_MAP
#
# The damage detection model outputs labels like "Damaged Front Bumper",
# "Damaged Boot", "Broken Windscreen" etc. The narrative module uses its
# own canonical names like "front bumper", "trunk", "windshield".
#
# This map bridges the two: any AI output label is normalised to the
# narrative canonical BEFORE matching. This is the single source of truth
# for that translation. Adding a new damage-detection class only requires
# adding one entry here.
# ---------------------------------------------------------------------------
DAMAGE_DETECTION_CANONICAL_MAP = {
    # Exact AI output → narrative canonical
    'damaged bonnet':           'bonnet',
    'damaged front bumper':     'front bumper',
    'damaged rear bumper':      'rear bumper',
    'damaged boot':             'boot',
    'damaged roof':             'roof',
    'broken windscreen':        'windshield',
    'broken rear windscreen':   'rear windshield',
    'damaged front door':       'front door',
    'damaged back door':        'rear door',
    'damaged wing':             'wing',
    'broken window':            'window',
    'damaged wheel':            'wheel',
    # Legacy labels (kept for backward compatibility)
    'damaged mirror':           'side mirror',
    'damaged door':             'front door',
}

# ---------------------------------------------------------------------------
# PART_SYNONYMS — Body parts ONLY.
#
# Canonical keys are the narrative module's internal names.
# Aliases cover every natural-language phrase a claimant might write,
# including positional descriptions ("back of the car"), colloquial Zambian
# terms, and common misspellings.
# ---------------------------------------------------------------------------
PART_SYNONYMS = {
    # ── Front Bumper ──────────────────────────────────────────────────────
    'front bumper': [
        'front bumper', 'front_bumper', 'front-bumper',
        'front of the car', 'front of my car', 'front of the vehicle',
        'front end', 'nose', 'front section',
        'front part', 'front portion', 'nose end',
    ],

    # ── Rear Bumper ───────────────────────────────────────────────────────
    'rear bumper': [
        'rear bumper', 'rear_bumper', 'rear-bumper', 'back bumper',
        'behind', 'back of the car', 'back of my car', 'back of the vehicle',
        'rear end', 'rear of the car', 'rear of my car', 'rear of the vehicle',
        'back end', 'tail end', 'back section', 'rear section',
        'hit from behind', 'hit from the back', 'hit from the rear',
        'rammed from behind', 'rear ended',
    ],

    # ── Bonnet / Hood ─────────────────────────────────────────────────────
    'bonnet': [
        'bonnet', 'hood', 'engine cover', 'engine hood',
        'front of the car', 'front lid', 'engine lid',
        'bonnet area', 'hood area',
    ],

    # ── Boot / Trunk ──────────────────────────────────────────────────────
    'boot': [
        'boot', 'trunk', 'rear hatch', 'tailgate', 'boot lid',
        'back of the car', 'back of my car', 'rear of the car',
        'luggage compartment', 'cargo area', 'back lid',
        'boot area', 'trunk area',
    ],

    # ── Roof ──────────────────────────────────────────────────────────────
    'roof': [
        'roof', 'top panel', 'car roof', 'roof panel',
        'top of the car', 'top of the vehicle', 'rooftop',
    ],

    # ── Windscreen (front) ────────────────────────────────────────────────
    'windshield': [
        'windshield', 'windscreen', 'front glass', 'front windscreen',
        'front windshield', 'windscreen glass', 'front window',
        'windshield glass', 'screen',
    ],

    # ── Rear Windscreen ───────────────────────────────────────────────────
    'rear windshield': [
        'rear windshield', 'rear windscreen', 'back glass', 'rear glass',
        'back windscreen', 'back windshield', 'rear window glass',
        'back window',
    ],

    # ── Wing / Fender ─────────────────────────────────────────────────────
    'wing': [
        'wing', 'fender', 'mudguard', 'quarter panel',
        'side panel', 'front wing', 'rear wing', 'wing panel',
        'fender panel',
    ],

    # ── Front Door ────────────────────────────────────────────────────────
    'front door': [
        'front door', 'driver door', 'front_door',
        'driver side door', 'front passenger door',
        'front left door', 'front right door',
    ],

    # ── Rear Door ─────────────────────────────────────────────────────────
    'rear door': [
        'rear door', 'back door', 'rear_door', 'passenger door',
        'rear left door', 'rear right door', 'back left door',
        'back right door', 'rear passenger door',
    ],

    # ── Window (side glass) ───────────────────────────────────────────────
    'window': [
        'window', 'side window', 'car window', 'glass window',
        'window glass', 'door glass', 'side glass',
    ],

    # ── Headlights ────────────────────────────────────────────────────────
    'headlight': [
        'headlight', 'headlamp', 'head lamp', 'front light',
        'front headlight', 'headlight assembly',
    ],

    # ── Tail Lights ───────────────────────────────────────────────────────
    'tail light': [
        'tail light', 'taillight', 'rear light', 'back light',
        'tail lamp', 'rear lamp', 'tail light assembly',
    ],

    # ── Side Mirror ───────────────────────────────────────────────────────
    'side mirror': [
        'side mirror', 'wing mirror', 'rearview mirror',
        'side view mirror', 'driver mirror', 'passenger mirror',
        'car mirror', 'door mirror',
    ],

    # ── Grille ────────────────────────────────────────────────────────────
    'grille': [
        'grille', 'grill', 'front grill', 'radiator grille',
        'front grille', 'bumper grille',
    ],

    # ── Wheel ─────────────────────────────────────────────────────────────
    'wheel': [
        'wheel', 'rim', 'tyre', 'tire',
        'alloy', 'alloy wheel', 'wheel rim',
        'tyre rim', 'flat tyre', 'burst tyre',
    ],
}

# ---------------------------------------------------------------------------
# PART_HIERARCHY — Generic and positional terms → specific canonical children.
#
# Children MUST use the same canonical names as PART_SYNONYMS keys so that
# parts_match() comparisons work correctly.
# ---------------------------------------------------------------------------
PART_HIERARCHY = {
    # Generic part family terms
    'bumper':  ['front bumper', 'rear bumper'],
    'door':    ['front door', 'rear door'],
    'light':   ['headlight', 'tail light'],
    'mirror':  ['side mirror'],
    'glass':   ['windshield', 'rear windshield', 'window'],

    # Positional terms — map to all parts in that zone of the vehicle.
    # These let the system match "the front was badly damaged" →
    # any of: front bumper, bonnet, windshield, headlight, grille.
    'front':   ['front bumper', 'bonnet', 'headlight', 'grille', 'windshield'],
    'back':    ['rear bumper', 'boot', 'tail light', 'rear windshield'],
    'rear':    ['rear bumper', 'boot', 'tail light', 'rear windshield'],
    'side':    ['front door', 'rear door', 'wing', 'side mirror', 'window'],
    'top':     ['roof'],
    'bottom':  ['wheel', 'front bumper', 'rear bumper'],
}

# ---------------------------------------------------------------------------
# DAMAGE_DESCRIPTORS — Words describing HOW a part was damaged, not WHAT part.
#
# FIX: These were previously inside PART_SYNONYMS as canonical entries,
# causing them to be extracted as "parts" and then failing to match against
# AI detections (which only report part names, not damage types). They are
# now in a separate set and completely ignored during part identification.
# ---------------------------------------------------------------------------
DAMAGE_DESCRIPTORS = {
    'scratch', 'scratched', 'scuff', 'scuffed',
    'dent', 'dented', 'denting',
    'crumpled', 'crumple',
    'smashed', 'smash',
    'crushed', 'crush',
    'broken', 'break', 'broke',
    'shattered', 'shatter',
    'cracked', 'crack',
    'bent', 'bend',
    'damaged', 'damage',
    'destroyed', 'deformed', 'collapsed',
    'hit', 'struck', 'impacted',
}


def normalize_part_name(part_name: str) -> str:
    """
    Normalize a part label to its canonical name.

    Handles both narrative input (e.g. "boot", "windscreen") and
    damage-detection output (e.g. "Damaged Boot", "Broken Windscreen")
    by first stripping the "Damaged"/"Broken" prefix that the AI adds,
    then resolving through DAMAGE_DETECTION_CANONICAL_MAP and PART_SYNONYMS.

    Priority order:
    1. Reject damage descriptors — they describe HOW, not WHAT.
    2. AI label map — strips prefix and resolves to narrative canonical.
    3. Exact canonical match in PART_SYNONYMS.
    4. Alias search (longest canonical first for specificity).
    5. Generic hierarchy term — return as-is.
    6. Unknown — return the cleaned string.
    """
    if not part_name:
        return ''
    clean = str(part_name).lower().strip().replace('_', ' ').replace('-', ' ')

    # 1. Reject damage descriptors
    if clean in DAMAGE_DESCRIPTORS:
        return ''

    # 2. AI label map — covers "damaged boot", "broken windscreen" etc.
    if clean in DAMAGE_DETECTION_CANONICAL_MAP:
        return DAMAGE_DETECTION_CANONICAL_MAP[clean]

    # Strip leading "damaged " or "broken " prefix and try again
    for prefix in ('damaged ', 'broken '):
        if clean.startswith(prefix):
            stripped = clean[len(prefix):]
            if stripped in DAMAGE_DETECTION_CANONICAL_MAP:
                return DAMAGE_DETECTION_CANONICAL_MAP[stripped]
            # Also try the stripped form directly in PART_SYNONYMS
            if stripped in PART_SYNONYMS:
                return stripped
            for canonical in sorted(PART_SYNONYMS, key=len, reverse=True):
                if stripped in PART_SYNONYMS[canonical]:
                    return canonical

    # 3. Exact canonical match
    if clean in PART_SYNONYMS:
        return clean

    # 4. Alias search, longest canonical first
    for canonical in sorted(PART_SYNONYMS, key=len, reverse=True):
        if clean in PART_SYNONYMS[canonical]:
            return canonical

    # 5. Generic hierarchy term
    if clean in PART_HIERARCHY:
        return clean

    return clean


def _build_alias_lookup() -> dict[str, str]:
    """
    Build a flat alias → canonical mapping from PART_SYNONYMS.
    Also adds generic hierarchy terms that map to themselves.
    Called once at module load; result is cached in _ALIAS_LOOKUP.
    """
    lookup: dict[str, str] = {}
    for canonical, aliases in PART_SYNONYMS.items():
        for alias in aliases:
            if alias not in lookup:
                lookup[alias] = canonical
    # Add generic hierarchy terms (map to themselves)
    for generic in PART_HIERARCHY:
        if generic not in lookup:
            lookup[generic] = generic
    return lookup


# Pre-built at module load for performance
_ALIAS_LOOKUP   = _build_alias_lookup()
_SORTED_ALIASES = sorted(_ALIAS_LOOKUP.keys(), key=len, reverse=True)


def extract_parts_from_narrative(narrative_lower: str) -> list[str]:
    """
    Extract mentioned vehicle parts from narrative text.

    FIX (canonical explosion / triple counting): The original approach
    iterated through PART_SYNONYMS and checked whether each synonym
    appeared anywhere in the text. This caused a single mention of
    "front bumper" to register three times (once for 'front bumper',
    once for 'rear bumper' via the shared alias "bumper", and once for
    'bumper').

    The new approach:
    - Scans the text directly, alias by alias, longest alias first.
    - Tracks which character positions have already been matched.
    - Once "front bumper" (11 chars) claims those positions, the shorter
      alias "bumper" cannot claim the same characters again.
    - Damage descriptors are absent from _ALIAS_LOOKUP so they are
      automatically ignored with no extra filtering needed.
    """
    found_parts: list[str] = []
    matched_positions: set[int] = set()

    for alias in _SORTED_ALIASES:
        for m in re.finditer(r'\b' + re.escape(alias) + r'\b', narrative_lower):
            start, end = m.start(), m.end()
            span = set(range(start, end))

            # Skip if this span was already claimed by a more specific match
            if span & matched_positions:
                continue

            canonical = _ALIAS_LOOKUP[alias]
            matched_positions |= span

            if canonical not in found_parts:
                found_parts.append(canonical)

    return found_parts


def parts_match(narrative_part: str, ai_part: str) -> bool:
    """
    Returns True if narrative_part and ai_part refer to the same component.

    FIX (parent-child matching): The original code used simple equality
    and synonym-list lookups, which broke in two directions:
    - Generic narrative term vs specific AI term:
      narrative says "bumper", AI found "front bumper" → was flagged as
      mismatch, now correctly passes (rule 2).
    - Specific narrative term vs generic AI term:
      narrative says "front bumper", AI reported "bumper" → now passes
      (rule 3).

    Rules applied in order:
    1. Exact canonical match.
    2. narrative_part is a generic parent of ai_part.
    3. ai_part is a generic parent of narrative_part.
    4. Both normalize to the same canonical via PART_SYNONYMS.
    """
    if narrative_part == ai_part:
        return True

    # Rule 2: narrative used a generic term, AI found a specific child
    if ai_part in PART_HIERARCHY.get(narrative_part, []):
        return True

    # Rule 3: AI reported a generic term, narrative was more specific
    if narrative_part in PART_HIERARCHY.get(ai_part, []):
        return True

    # Rule 4: both resolve to the same canonical through normalization
    norm_n = normalize_part_name(narrative_part)
    norm_a = normalize_part_name(ai_part)
    if norm_n and norm_a and norm_n == norm_a:
        return True

    return False


def analyze_incident_narrative(claim):
    """
    Analyzes the claim narrative text for:
    1. Incident Location details (Road/Street Name, Area/Suburb, Town/City).
    2. Damaged Parts mentioned in text vs AI detected parts on uploaded images.

    Returns a structured dictionary with analysis results, scores, and status flags.
    """
    narrative_text = (getattr(claim, 'narrative', '') or '').strip()
    narrative_lower = narrative_text.lower()

    # =========================================================================
    # 1. INCIDENT LOCATION ANALYSIS
    # =========================================================================
    official_location = (getattr(claim, 'incident_location', '') or '').strip()
    official_parts = [p.strip() for p in official_location.split(',') if p.strip()]

    detected_towns = []
    detected_roads = []
    detected_areas = []
    osm_verified   = []

    # ── Step 1: Regex extracts candidates ─────────────────────────────────────
    regex_towns = []
    for town in ZAMBIAN_TOWNS:
        if re.search(r'\b' + re.escape(town) + r'\b', narrative_lower):
            t = town.title()
            if t not in regex_towns:
                regex_towns.append(t)

    regex_roads = []
    road_patterns = [
        # Proper-noun road names (capitalized word(s) + road type)
        r'\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*\s+(?:Road|Rd|Avenue|Ave|Street|St|'
        r'Way|Highway|Drive|Drv|Lane|Ln|Boulevard|Blvd|Expressway|Bypass|Junction))\b',
        # Well-known Zambian roads hardcoded for reliability
        r'\b(Great East Road|Great North Road|Independence Avenue|Cairo Road|Kafue Road|'
        r'Cha Cha Cha Road|Freedom Way|Chiwala Road|Kitwe Road|Ndola Road|Luanshya Road|'
        r'Mumbwa Road|Leopards Hill Road|Los Angeles Boulevard|Alick Nkhata Road|'
        r'Church Road|Long Acres Road|Addis Ababa Drive)\b',
    ]
    for pattern in road_patterns:
        for m in re.findall(pattern, narrative_text, flags=re.IGNORECASE):
            road_str = (m if isinstance(m, str) else m[0]).strip().title()
            if road_str and road_str not in regex_roads:
                regex_roads.append(road_str)

    # Generic road fallback — only triggers when no named roads were found.
    # FIX: Requires a capitalized proper noun before the road-type word.
    # Previously matched phrases like "give way", "drive safely", "one way".
    if not regex_roads:
        for m in re.finditer(
            r'\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)\s+'
            r'(?:Road|Street|Avenue|Highway|Drive|Lane)\b',
            narrative_text
        ):
            r_title = m.group(0).strip().title()
            if r_title and r_title not in regex_roads:
                regex_roads.append(r_title)

    regex_areas = []
    if official_parts:
        first_part = official_parts[0]
        if first_part.lower() in narrative_lower:
            regex_areas.append(first_part.title())

    # FIX: Added re.IGNORECASE so lowercase location names are captured.
    # Previously only names starting with a capital letter were extracted,
    # missing informal Zambian narratives like "near chaisa" or "in chawama".
    for match in re.findall(
        r'\b(?:in|near|around|at|opposite|area of)\s+'
        r'([A-Za-z][a-zA-Z0-9\s]{2,20}?)'
        r'(?=\s+(?:road|street|avenue|way|the|and|when|while|where|which|at|with|on)'
        r'|\s*[,.]|$)',
        narrative_text,
        flags=re.IGNORECASE
    ):
        mc = re.split(
            r'\b(?:and|when|while|the|where|which|on|at|with)\b',
            match.strip().title(), flags=re.IGNORECASE
        )[0].strip()
        if len(mc) > 2 and mc not in regex_towns and mc not in regex_roads and mc not in regex_areas:
            regex_areas.append(mc)

    # ── Step 2: OSM verifies each candidate regex found ───────────────────────
    osm_available  = False
    osm_town_hits  = []
    osm_road_hits  = []
    osm_area_hits  = []

    try:
        all_candidates = list(dict.fromkeys(
            regex_roads + regex_areas + regex_towns +
            _candidate_phrases(narrative_text)
        ))

        for phrase in all_candidates[:15]:
            result = _nominatim_lookup(phrase)
            if not result:
                continue

            addr = result.get('address', {})
            if addr.get('country_code', '').lower() != 'zm':
                continue   # reject anything outside Zambia

            osm_available = True
            info  = _extract_osm_place_info(result)
            display = result.get('display_name', '').split(',')[0].strip()

            if display and display not in osm_verified:
                osm_verified.append(display)

            osm_type  = result.get('type', '')
            osm_class = result.get('class', '')

            if info['road']:
                r = info['road'].title()
                if r not in osm_road_hits:
                    osm_road_hits.append(r)
            if info['town']:
                t = info['town'].title()
                if t not in osm_town_hits:
                    osm_town_hits.append(t)
            if info['suburb']:
                s = info['suburb'].title()
                if s not in osm_area_hits:
                    osm_area_hits.append(s)

            if osm_class in ('highway', 'road') or osm_type in (
                'road', 'residential', 'primary', 'secondary', 'tertiary'
            ):
                if display and display not in osm_road_hits:
                    osm_road_hits.append(display)
            if osm_type in ('suburb', 'neighbourhood', 'quarter', 'village', 'hamlet'):
                if display and display not in osm_area_hits:
                    osm_area_hits.append(display)
            if osm_type in ('city', 'town', 'municipality'):
                if display and display not in osm_town_hits:
                    osm_town_hits.append(display)

    except Exception:
        pass   # OSM is best-effort — never crash the analysis

    # ── Step 3: Build final buckets ────────────────────────────────────────────
    # FIX (OSM transparency): Track whether each bucket is OSM-confirmed or a
    # regex-only fallback. The original code silently mixed both, so the
    # assessor couldn't tell whether a detected town was verified or just a
    # regex guess. These flags are now included in the returned dict.
    towns_osm_confirmed = bool(osm_available and osm_town_hits)
    roads_osm_confirmed = bool(osm_available and osm_road_hits)
    areas_osm_confirmed = bool(osm_available and osm_area_hits)

    if osm_available:
        detected_towns = osm_town_hits or regex_towns
        detected_roads = osm_road_hits or regex_roads
        detected_areas = osm_area_hits or regex_areas
    else:
        detected_towns = regex_towns
        detected_roads = regex_roads
        detected_areas = regex_areas

    # ── Scoring ────────────────────────────────────────────────────────────────
    has_town = len(detected_towns) > 0
    has_road = len(detected_roads) > 0
    has_area = len(detected_areas) > 0

    location_score = 0
    if has_town: location_score += 40
    if has_road: location_score += 40
    if has_area: location_score += 20
    if osm_verified: location_score = min(100, location_score + 10)

    if location_score >= 80:
        loc_status = 'passed'
        loc_msg = "Location is well-detailed in the narrative (Road, Area, and Town identified)."
        if osm_verified:
            loc_msg += f" OSM confirmed: {', '.join(osm_verified[:3])}."
    elif location_score >= 40:
        loc_status = 'warning'
        loc_msg = "Location partially specified in narrative (missing exact street name or town)."
    else:
        loc_status = 'failed'
        loc_msg = "No specific location details (road, area, or town) found in the narrative text."

    # =========================================================================
    # 2. DAMAGED PARTS & AI IMAGE CROSS-MATCH
    # =========================================================================

    # FIX: Use the new extract_parts_from_narrative() instead of the old loop.
    # This prevents canonical explosion and ignores damage descriptor words.
    stated_narrative_parts = extract_parts_from_narrative(narrative_lower)

    # Safely retrieve claim images
    images = []
    if getattr(claim, 'pk', None):
        try:
            images = list(claim.images.all())
        except Exception:
            images = []

    ai_detected_parts = []
    for img in images:
        if getattr(img, 'detected_damages', None):
            for d in img.detected_damages:
                part_label = d.get('part') if isinstance(d, dict) else str(d)
                norm = normalize_part_name(part_label)
                if norm and norm not in ai_detected_parts:
                    ai_detected_parts.append(norm)

    form_selected_parts = [
        normalize_part_name(p)
        for p in (getattr(claim, 'damaged_parts', []) or [])
        if p and normalize_part_name(p)
    ]

    matched_parts    = []
    mismatched_parts = []
    all_ai_and_form_parts = list(set(ai_detected_parts + form_selected_parts))

    # FIX: Use parts_match() which implements the parent-child hierarchy.
    # Previously this used simple equality + synonym-list membership, which
    # broke when narrative used a generic term and AI returned a specific one.
    for n_part in stated_narrative_parts:
        match_found = any(
            parts_match(n_part, ai_part)
            for ai_part in all_ai_and_form_parts
        )
        if match_found:
            if n_part not in matched_parts:
                matched_parts.append(n_part)
        else:
            if n_part not in mismatched_parts:
                mismatched_parts.append(n_part)

    if stated_narrative_parts:
        match_pct = int((len(matched_parts) / len(stated_narrative_parts)) * 100)
    else:
        match_pct = 0

    if stated_narrative_parts and len(matched_parts) == len(stated_narrative_parts):
        parts_status = 'passed'
        parts_msg = (
            f"100% Match — Stated narrative parts "
            f"({', '.join(p.title() for p in stated_narrative_parts)}) "
            f"align exactly with AI image detections."
        )
    elif matched_parts:
        parts_status = 'warning'
        parts_msg = (
            f"Partial Match ({match_pct}%) — "
            f"Stated parts: {', '.join(p.title() for p in stated_narrative_parts)}. "
            f"Matched with AI: {', '.join(p.title() for p in matched_parts)}."
        )
    elif stated_narrative_parts and not matched_parts:
        parts_status = 'failed'
        parts_msg = (
            f"Mismatch Warning — Narrative states damage to "
            f"{', '.join(p.title() for p in stated_narrative_parts)}, "
            f"but AI detected: "
            f"{', '.join(p.title() for p in all_ai_and_form_parts) if all_ai_and_form_parts else 'No vehicle damage detected'}."
        )
    else:
        parts_status = 'warning'
        parts_msg = "No specific damaged body parts explicitly named in the narrative text."

    # FIX (artificial 50): The original code used a fake sub-score of 50 when
    # no parts were mentioned in the narrative. This inflated the overall score
    # for incomplete claims. Now it uses 0, which correctly penalises a claim
    # that provides no part-level detail.
    parts_sub_score = match_pct if stated_narrative_parts else 0
    overall_score   = int((location_score * 0.5) + (parts_sub_score * 0.5))

    if loc_status == 'passed' and parts_status in ('passed', 'warning'):
        overall_status = 'passed'
    elif loc_status == 'failed' or parts_status == 'failed':
        overall_status = 'failed'
    else:
        overall_status = 'warning'

    return {
        'location_analysis': {
            'status':               loc_status,
            'score':                location_score,
            'has_town':             has_town,
            'has_road':             has_road,
            'has_area':             has_area,
            'detected_towns':       [t.title() for t in detected_towns],
            'detected_roads':       [r.title() for r in detected_roads],
            'detected_areas':       [a.title() for a in detected_areas],
            'osm_verified':         osm_verified,
            # FIX: New transparency flags so the assessor knows which results
            # were OSM-confirmed vs regex-only fallback
            'towns_osm_confirmed':  towns_osm_confirmed,
            'roads_osm_confirmed':  roads_osm_confirmed,
            'areas_osm_confirmed':  areas_osm_confirmed,
            'official_location':    official_location,
            'message':              loc_msg,
        },
        'parts_analysis': {
            'status':               parts_status,
            'score':                match_pct,
            'narrative_parts':      [p.title() for p in stated_narrative_parts],
            'ai_detected_parts':    [p.title() for p in ai_detected_parts],
            'form_selected_parts':  [p.title() for p in form_selected_parts],
            'matched_parts':        [p.title() for p in matched_parts],
            'mismatched_parts':     [p.title() for p in mismatched_parts],
            'message':              parts_msg,
        },
        'overall_status': overall_status,
        'overall_score':  overall_score,
    }