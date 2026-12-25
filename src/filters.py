from __future__ import annotations

import re
from typing import Optional

from src.models import FilterResult, Listing

# Core Navi Mumbai nodes closer to the user — receive a gentle ranking boost
CORE_NAVI_MUMBAI_AREAS = [
    ("seawoods", "Seawoods"),
    ("nerul", "Nerul"),
    ("cbd belapur", "CBD Belapur"),
    ("belapur", "CBD Belapur"),
    ("vashi", "Vashi"),
    ("sanpada", "Sanpada"),
    ("kharghar", "Kharghar"),
]

OTHER_NAVI_MUMBAI_AREAS = [
    ("ulwe", "Ulwe"),
    ("new panvel", "New Panvel"),
    ("panvel", "Panvel"),
    ("turbhe", "Turbhe"),
    ("koparkhairane", "Koparkhairane"),
    ("kopar khairane", "Koparkhairane"),
    ("ghansoli", "Ghansoli"),
    ("airoli", "Airoli"),
    ("juinagar", "Juinagar"),
    ("kamothe", "Kamothe"),
    ("kalamboli", "Kalamboli"),
    ("taloja", "Taloja"),
    ("rabale", "Rabale"),
    ("mahape", "Mahape"),
    ("navi mumbai", "Navi Mumbai"),
]

ALL_NAVI_MUMBAI_AREAS = CORE_NAVI_MUMBAI_AREAS + OTHER_NAVI_MUMBAI_AREAS
CORE_AREA_NAMES = {label for _, label in CORE_NAVI_MUMBAI_AREAS}

# Explicitly rejected Mumbai suburbs, Thane, and far-off regions
# Word-boundary matching ensures "khar" does NOT match "kharghar".
REJECTED_AREAS = [
    "andheri",
    "powai",
    "bandra",
    "vile parle",
    "juhu",
    "santacruz",
    "khar",
    "dadar",
    "goregaon",
    "malad",
    "kandivali",
    "borivali",
    "dahisar",
    "kurla",
    "chembur",
    "ghatkopar",
    "mulund",
    "bhandup",
    "vikhroli",
    "kanjurmarg",
    "thane",
    "mira road",
    "bhayandar",
    "kalyan",
    "dombivli",
    "lower parel",
    "worli",
    "colaba",
    "fort",
    "charni road",
    "sion",
    "matunga",
    "wadala",
    "parel",
    "byculla",
    "koper khairane",  # never matches, kept harmless? No, omit typos from reject!
    "versova",
    "marol",
    "saki naka",
    "bhiwandi",
    "vasai",
    "virar",
    "pune",
    "bangalore",
    "bengaluru",
    "hyderabad",
    "delhi",
    "noida",
    "gurgaon",
]
REJECTED_AREAS = [a for a in REJECTED_AREAS if a != "koper khairane"]

PREFERRED_BRANDS = [
    ("featherlite", "Featherlite"),
    ("wakefit", "Wakefit"),
    ("green soul", "Green Soul"),
    ("greensoul", "Green Soul"),
    ("godrej interio", "Godrej Interio"),
    ("godrej", "Godrej Interio"),
    ("transteel", "Transteel"),
    ("steelcase", "Steelcase"),
    ("herman miller", "Herman Miller"),
    ("ikea", "IKEA"),
    ("cellbell", "Cellbell"),
    ("da urban", "Da Urban"),
    ("drogo", "Drogo"),
    ("savya home", "Savya Home"),
]

# Keywords indicating a listing actually involves a chair
CHAIR_KEYWORDS_RE = re.compile(
    r"\b(chairs?|ergonomic|featherlite|wakefit|green\s*soul|godrej\s*interio|"
    r"mesh\s+chair|office\s+chair|revolving\s+chair|high[\s-]?back|swivel\s+chair|work\s+chair)\b",
    re.IGNORECASE,
)

# WTB / "looking for" intent
WTB_RE = re.compile(
    r"(\[?\s*wtb\s*\]?|want\s+to\s+buy|looking\s+for|looking\s+to\s+buy|"
    r"anyone\s+selling|need\s+a\s+(?:used\s+|good\s+|office\s+|ergonomic\s+)?chair|"
    r"planning\s+to\s+buy|recommendation|suggest\s+(?:me\s+)?a\s+chair|"
    r"which\s+chair\s+should|help\s+me\s+choose|is\s+this\s+chair\s+worth)",
    re.IGNORECASE,
)

# Sold / unavailable intent (check title strongly, and clear phrases in body)
SOLD_TITLE_RE = re.compile(
    r"(\[?\s*sold\s*\]?|sold\s+out|booked|reserved|no\s+longer\s+available|closed)",
    re.IGNORECASE,
)
SOLD_BODY_RE = re.compile(
    r"\b(update\s*:\s*sold|item\s+(?:is\s+)?sold|chair\s+(?:is\s+)?sold|already\s+sold|no\s+longer\s+available)\b",
    re.IGNORECASE,
)

# Clearly non-office chairs
NON_OFFICE_RE = re.compile(
    r"\b(dining\s+chairs?|plastic\s+chairs?|bar\s+stools?|wheel\s?chairs?|"
    r"car\s+seats?|baby\s+high\s*chairs?|kids?\s+chairs?|massage\s+chairs?|"
    r"recliner\s+sofa|bean\s+bags?|salon\s+chairs?|camp(?:ing)?\s+chairs?|folding\s+stools?)\b",
    re.IGNORECASE,
)

# Multi-item move-out posts (bundle price might be for everything, not just the chair)
BUNDLE_RE = re.compile(
    r"\b(move[\s-]?out|moving\s+out|relocat(?:ing|ion)|leaving\s+(?:the\s+)?city|"
    r"clearance\s+sale|multiple\s+items|furniture\s+sale|everything\s+must\s+go|"
    r"combo|bundle|full\s+setup|table\s+and\s+chair|desk\s+and\s+chair)\b",
    re.IGNORECASE,
)

# Price extraction patterns (INR)
PRICE_PATTERNS = [
    # ₹3,000 | Rs. 3500 | INR 2,800 | 3000/-
    re.compile(
        r"(?:₹|rs\.?|inr)\s*([\d,]{3,6})(?:\s*/-)?",
        re.IGNORECASE,
    ),
    # 3k | 3.5k | 2.8 k
    re.compile(
        r"\b(\d+(?:\.\d{1,2})?)\s*k\b",
        re.IGNORECASE,
    ),
    # 3000/- or 3,000/-
    re.compile(
        r"\b([\d,]{3,6})\s*/-",
    ),
]


def _word_match(term: str, text: str) -> bool:
    return re.search(rf"\b{re.escape(term)}\b", text, re.IGNORECASE) is not None


def detect_area(text: str, source: str, location_raw: str = "") -> tuple[Optional[str], bool, bool]:
    """
    Returns (area_label, is_core_area, passed_geo).
    """
    combined = f"{location_raw} {text}"

    # 1. Check explicit Navi Mumbai whitelist first
    matched_nm: Optional[str] = None
    for pattern, label in ALL_NAVI_MUMBAI_AREAS:
        if _word_match(pattern, combined):
            matched_nm = label
            break

    # 2. Check explicit rejected Mumbai suburbs / Thane
    matched_rejected: Optional[str] = None
    for area in REJECTED_AREAS:
        if _word_match(area, combined):
            matched_rejected = area.title()
            break

    if matched_rejected and not matched_nm:
        return matched_rejected, False, False

    if matched_nm:
        # Guard against "moving from Bandra to X" ambiguity: if explicit location_raw is rejected, reject
        if location_raw:
            for area in REJECTED_AREAS:
                if _word_match(area, location_raw) and not any(
                    _word_match(p, location_raw) for p, _ in ALL_NAVI_MUMBAI_AREAS
                ):
                    return area.title(), False, False
        return matched_nm, matched_nm in CORE_AREA_NAMES, True

    # 3. No explicit area mentioned: trust r/navimumbai posts only if no rejected city appeared
    if source.lower().startswith("reddit:r/navimumbai"):
        return "Navi Mumbai (unspecified)", False, True

    return None, False, False


def detect_brand(text: str) -> Optional[str]:
    for pattern, label in PREFERRED_BRANDS:
        if _word_match(pattern, text):
            return label
    return None


def extract_prices_inr(text: str) -> list[int]:
    """Extract plausible INR chair prices (₹500 – ₹50,000) from text."""
    prices: list[int] = []
    # Explicit currency patterns
    for m in PRICE_PATTERNS[0].finditer(text):
        raw = m.group(1).replace(",", "")
        if raw.isdigit():
            val = int(raw)
            if 500 <= val <= 50000:
                prices.append(val)
    # "3k" / "3.5k" patterns
    for m in PRICE_PATTERNS[1].finditer(text):
        val = int(float(m.group(1)) * 1000)
        if 500 <= val <= 50000:
            prices.append(val)
    # "3000/-" patterns
    for m in PRICE_PATTERNS[2].finditer(text):
        raw = m.group(1).replace(",", "")
        if raw.isdigit():
            val = int(raw)
            if 500 <= val <= 50000:
                prices.append(val)
    return prices


def run_deterministic_filter(
    listing: Listing,
    target_budget_inr: int = 3000,
    max_negotiable_inr: int = 4500,
) -> FilterResult:
    """Fast, zero-token pre-LLM filter enforcing hard rules."""
    title = listing.title or ""
    body = listing.description or ""
    full_text = f"{title}\n{body}"

    # 1. Must be about a chair
    if not CHAIR_KEYWORDS_RE.search(full_text):
        return FilterResult(passed=False, reason="not_chair_related")

    # 2. Reject WTB / advice / question posts
    if WTB_RE.search(title) or WTB_RE.search(body[:300]):
        return FilterResult(passed=False, reason="wtb_or_question")

    # 3. Reject sold / unavailable posts
    if SOLD_TITLE_RE.search(title) or SOLD_BODY_RE.search(full_text):
        return FilterResult(passed=False, reason="already_sold")

    is_bundle = bool(BUNDLE_RE.search(full_text))

    # 4. Reject clearly non-office chairs unless it's a multi-item bundle that also mentions office/ergo
    if NON_OFFICE_RE.search(title) and not re.search(
        r"\b(office|ergonomic|mesh|featherlite|wakefit|green\s*soul|godrej)\b",
        title,
        re.IGNORECASE,
    ):
        return FilterResult(passed=False, reason="non_office_chair")

    # 5. Strict geo-filter (Navi Mumbai only)
    area, is_core, passed_geo = detect_area(full_text, listing.source, listing.location_raw)
    if not passed_geo:
        if area:
            return FilterResult(
                passed=False,
                reason=f"rejected_area:{area}",
                detected_area=area,
            )
        return FilterResult(passed=False, reason="no_navi_mumbai_area")

    # 6. Budget check
    detected_price: Optional[int] = listing.price_inr
    if detected_price is None:
        extracted = extract_prices_inr(full_text)
        if extracted:
            # For single-item listings, pick the first mentioned price; for bundles, pick the lowest
            detected_price = min(extracted) if is_bundle else extracted[0]

    negotiable_band = False
    if detected_price is not None:
        if detected_price > max_negotiable_inr and not is_bundle:
            return FilterResult(
                passed=False,
                reason=f"over_budget:{detected_price}",
                detected_area=area,
                is_core_area=is_core,
                detected_price_inr=detected_price,
                is_bundle_post=is_bundle,
            )
        if target_budget_inr < detected_price <= max_negotiable_inr:
            negotiable_band = True

    brand = detect_brand(full_text)

    return FilterResult(
        passed=True,
        reason="passed",
        detected_area=area,
        is_core_area=is_core,
        detected_price_inr=detected_price,
        price_negotiable_band=negotiable_band,
        is_bundle_post=is_bundle,
        preferred_brand=brand,
    )
