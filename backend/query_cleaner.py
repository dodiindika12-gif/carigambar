"""Smart Query Cleaner for normalizing noisy Indonesian marketplace product titles."""

from __future__ import annotations

import re
from dataclasses import dataclass

# Marketplace promotional / noise phrases to strip before extracting core product terms
NOISE_PHRASES = (
    r"\bready\s+stock\b",
    r"\boriginal\s+100%\b",
    r"\b100%\s+original\b",
    r"\b100%\s+ori\b",
    r"\boriginal\b",
    r"\bori\b",
    r"\bbpom\b",
    r"\btermurah\b",
    r"\bterlaris\b",
    r"\bbest\s+seller\b",
    r"\bfree\s+gift\b",
    r"\bpromo\b",
    r"\bdiskon\b",
    r"\bgrosir\b",
    r"\bCOD\b",
    r"\bresmi\b",
    r"\bofficial\s+store\b",
    r"\bnew\s+packaging\b",
    r"\bkemasan\s+baru\b",
    r"\btahan\s+lama\b",
    r"\ball\s+variant\b",
    r"\ball\s+shade\b",
    r"\bhalal\b",
)

# Common Indonesian beauty spelling normalizations
SPELLING_NORMALIZATIONS: dict[str, str] = {
    "bengkuang": "Bengkoang",
}

# Acronyms that should stay uppercase in normalized search queries
UPPERCASE_ACRONYMS = {
    "OMG",
    "SPF",
    "PA",
    "UV",
    "BB",
    "CC",
    "DD",
    "AHA",
    "BHA",
    "PHA",
    "HA",
    "DNA",
    "RNA",
    "BPOM",
    "LED",
    "PH",
    "XL",
    "XXL",
}

# Units that should stay lowercase
LOWERCASE_UNITS = {"ml", "gr", "g", "mg", "kg", "l", "oz", "pcs", "pc"}

# Brand aliases where long marketing expansion appears right after the short brand name
BRAND_EXPANSION_PREFIXES: dict[str, list[str]] = {
    "OMG": ["oh my glam"],
    "Y.O.U": ["you", "you beauty"],
    "SKINTIFIC": ["skintific official"],
    "WARDAH": ["wardah beauty"],
    "EMINA": ["emina cosmetics"],
    "SOMETHINC": ["somethinc official"],
    "MAKE OVER": ["makeover"],
}

# Filler descriptors commonly appended in Indonesian marketplace titles
DESCRIPTIVE_FILLER_WORDS = {
    "pembersih wajah",
    "toner wajah",
    "pelembab wajah",
    "sabun wajah",
    "cuci muka",
    "lipstik tahan lama",
    "lip cream tahan lama",
    "perawatan wajah",
    "skincare",
    "kosmetik",
}


@dataclass(frozen=True)
class CleanQueryResult:
    """Structured output from Smart Query Cleaner."""

    query: str
    brand: str
    core_name: str
    variant_part: str


def _strip_brackets_and_emojis(text: str) -> str:
    cleaned = re.sub(r"\[[^\]]*\]|\([^)]*\)|【[^】]*】|\{[^}]*\}", " ", text)
    # Remove emoji / pictograph unicode blocks while preserving ASCII & Latin characters
    cleaned = re.sub(r"[\U00010000-\U0010ffff]", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _strip_noise_phrases(text: str) -> str:
    out = text
    for pattern in NOISE_PHRASES:
        out = re.sub(pattern, " ", out, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", out).strip()


def _clean_variant_segment(raw_variant: str) -> str:
    """Normalize trailing variant segments like 'BENGKUANG,200ml' or '13 LATTE'."""
    if not raw_variant:
        return ""
    text = _strip_brackets_and_emojis(raw_variant)
    text = _strip_noise_phrases(text)
    # Replace comma / pipe / plus separators between shade & size with spaces
    text = re.sub(r"[,|;]+", " ", text)
    # Remove leading symbols or "No."/"Shade" noise if redundant
    text = re.sub(r"\b(?:variant|varian|shade|warna|ukuran|size)\s*[:\-]?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text).strip(" -/,")
    if text.lower() in {"default", "standard", "normal", "regular", "-"}:
        return ""
    return text


def _remove_redundant_brand(core: str, brand: str) -> str:
    """Strip duplicated brand names or known brand expansions from the start of core name."""
    if not brand:
        return core
    c = core.strip()
    b_clean = re.sub(r"\s+", " ", brand.strip())
    # Remove leading brand token if repeated
    pattern = rf"^(?:{re.escape(b_clean)})(?:\s*[:\-]\s*|\s+)"
    c = re.sub(pattern, "", c, flags=re.IGNORECASE).strip()

    for b_key, expansions in BRAND_EXPANSION_PREFIXES.items():
        if b_clean.upper() == b_key:
            for exp in expansions:
                c = re.sub(rf"^{re.escape(exp)}\s+", "", c, flags=re.IGNORECASE).strip()
    return c


def _clean_core_segment(raw_core: str) -> str:
    """Extract the clean core product name from the primary title segment."""
    text = _strip_brackets_and_emojis(raw_core)
    text = _strip_noise_phrases(text)

    # If segment contains slash-separated alternatives (e.g. 'Facial Lotion 200ml / 100ml / Bengkoang'),
    # keep the primary product title before the first slash unless it's a compound ratio like '2-in-1' or 'SPF 50+/PA+++'
    if "/" in text:
        parts = [p.strip() for p in text.split("/") if p.strip()]
        if parts:
            # Preserve PA+++ after SPF if split right on SPF.../PA+++
            if len(parts) >= 2 and re.search(r"spf\s*\d+\+?$", parts[0], re.I) and parts[1].upper().startswith("PA"):
                text = f"{parts[0]}/{parts[1]}"
            else:
                text = parts[0]

    # Strip multi-range shade/size listings like "Shade 1-15", "No 1-10", "No. 01-12"
    text = re.sub(r"\b(?:shade|shades|no\.?|nomor|varian|warna)\s*\d+\s*[-–]\s*\d+\b", " ", text, flags=re.IGNORECASE)

    # Strip inline net-weight / pack counts that clutter search queries when variant/size is tracked separately
    # e.g., "34 3.5g" or "3.5gr" or "16 Jam"
    text = re.sub(r"\b\d+(?:[.,]\d+)?\s*(?:gr?|mg)\b", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\b\d+\s*jam\b", " ", text, flags=re.IGNORECASE)

    # Strip trailing or dangling standalone catalog index numbers (e.g., "Matte Kiss 34")
    # while keeping legitimate product codes like "SPF 35", "5X", "B12", "C10", "24H", "No 1"
    text = re.sub(r"(?<!SPF\s)(?<!PA\s)(?<!Vitamin\s)(?<!No\s)\b\d{1,3}\b(?=\s*$|\s+\d)", " ", text, flags=re.IGNORECASE)

    # Strip multi-option trailing volumes inside core when variant carries size (e.g. "200ml")
    text = re.sub(r"\b\d+(?:[.,]\d+)?\s*(?:ml|l)\b", " ", text, flags=re.IGNORECASE)

    # Strip common Indonesian marketplace descriptive fillers
    for filler in DESCRIPTIVE_FILLER_WORDS:
        text = re.sub(rf"\b{re.escape(filler)}\b", " ", text, flags=re.IGNORECASE)

    text = re.sub(r"\s+", " ", text).strip(" -/,:")
    return text


def _smart_title_case(text: str) -> str:
    """Format query tokens cleanly with proper casing for brands, acronyms, and units."""
    tokens = text.split()
    out: list[str] = []
    for tok in tokens:
        raw_clean = tok.strip()
        if not raw_clean:
            continue
        low = raw_clean.lower()

        # Check explicit unit match like "200ml", "30gr", "40ML"
        unit_match = re.match(r"^(\d+(?:[.,]\d+)?)(ml|gr|g|mg|kg|l|oz)$", low)
        if unit_match:
            num, unit = unit_match.groups()
            out.append(f"{num}{unit}")
            continue

        # Check multiplier like "5x" -> "5X"
        mult_match = re.match(r"^(\d+)x$", low)
        if mult_match:
            out.append(f"{mult_match.group(1)}X")
            continue

        # Check SPF/PA expressions like PA+++
        if low.startswith("pa+"):
            out.append(raw_clean.upper())
            continue

        if low in SPELLING_NORMALIZATIONS:
            out.append(SPELLING_NORMALIZATIONS[low])
            continue

        upper = raw_clean.upper()
        if upper in UPPERCASE_ACRONYMS:
            out.append(upper)
            continue

        if low in LOWERCASE_UNITS:
            out.append(low)
            continue

        # Preserve dotted brands like Y.O.U
        if "." in raw_clean and len(raw_clean) <= 6 and raw_clean.replace(".", "").isalpha():
            out.append(raw_clean.upper())
            continue

        out.append(raw_clean.capitalize())
    return " ".join(out)


def clean_product_query(
    brand: str = "",
    product_name: str = "",
    variant: str = "",
) -> CleanQueryResult:
    """
    Convert a verbose marketplace catalog title into a short, accurate search query.

    Example:
      brand="OVALE",
      product_name="OVALE Facial Lotion - Pembersih Wajah 200ml / 100ml / 60ml / Toner Wajah / Bengkoang / Lemon - BENGKUANG,200ml"
      -> "Ovale Facial Lotion Bengkoang 200ml"
    """
    raw_name = _strip_brackets_and_emojis(product_name or "")
    raw_brand = _strip_brackets_and_emojis(brand or "").strip()
    raw_variant = (variant or "").strip()

    # Split by dash separators (" - ") or pipe (" | ")
    segments = [s.strip() for s in re.split(r"\s+[-–|]\s+|\s+-\s*", raw_name) if s.strip()]

    core_segment = segments[0] if segments else raw_name
    extracted_variant = ""

    if len(segments) >= 2:
        # The last segment after "-" is typically the chosen variant/shade/size
        tail = segments[-1]
        # Avoid treating a pure descriptor middle-chunk as variant if tail itself looks like multi-option spam
        if "/" not in tail or len(tail) <= 32:
            extracted_variant = tail
        elif len(segments) >= 3:
            extracted_variant = segments[-1]

    # Infer brand from first token if brand column was empty
    effective_brand = raw_brand
    if not effective_brand and core_segment:
        first_word = core_segment.split()[0]
        if first_word.isupper() and len(first_word) >= 2:
            effective_brand = first_word

    core_without_brand = _remove_redundant_brand(core_segment, effective_brand)
    clean_core = _clean_core_segment(core_without_brand)

    # Prefer explicit variant column only if trailing variant wasn't already extracted,
    # or merge missing tokens (e.g. extracted "30gr", explicit "30gr" -> no duplicate)
    clean_tail_variant = _clean_variant_segment(extracted_variant)
    clean_col_variant = _clean_variant_segment(raw_variant)

    if clean_tail_variant and clean_col_variant:
        # Pick the richer one or merge non-overlapping tokens
        tail_tokens = clean_tail_variant.lower().split()
        col_tokens = clean_col_variant.lower().split()
        if set(col_tokens).issubset(set(tail_tokens)):
            final_variant = clean_tail_variant
        elif set(tail_tokens).issubset(set(col_tokens)):
            final_variant = clean_col_variant
        else:
            final_variant = clean_tail_variant
    else:
        final_variant = clean_tail_variant or clean_col_variant

    # Special case: if core lost its volume (e.g. "40ml") and variant only has "40ml", keep it via final_variant.
    # Avoid duplicating variant tokens already present in clean_core
    core_lower_tokens = set(clean_core.lower().split())
    filtered_var_tokens: list[str] = []
    for tok in final_variant.split():
        norm_tok = SPELLING_NORMALIZATIONS.get(tok.lower(), tok).lower()
        if norm_tok not in core_lower_tokens:
            filtered_var_tokens.append(tok)
    final_variant = " ".join(filtered_var_tokens)

    # Build final token list: Brand + Core + Variant
    parts = [p for p in (effective_brand, clean_core, final_variant) if p]
    raw_combined = " ".join(parts)
    formatted_query = _smart_title_case(raw_combined)

    # Fallback if aggressive cleaning emptied the query
    if not formatted_query.strip():
        formatted_query = _smart_title_case(raw_name[:80])

    return CleanQueryResult(
        query=formatted_query,
        brand=_smart_title_case(effective_brand) if effective_brand else "",
        core_name=_smart_title_case(clean_core) if clean_core else "",
        variant_part=_smart_title_case(final_variant) if final_variant else "",
    )
