"""Reference-free checks for visible Devanagari OCR output."""

import re
from typing import Optional
import unicodedata as ud

from .engines import Box

VIRAMA = "\u094d"
NUKTA = "\u093c"
JOINERS = "\u200c\u200d"


def consonant(char: str) -> bool:
    return ud.name(char, "").startswith("DEVANAGARI LETTER ") and (
        "\u0915" <= char <= "\u0939" or "\u0958" <= char <= "\u095f"
        or "\u0978" <= char <= "\u097f"
    )


def matra(char: str) -> bool:
    return ud.name(char, "").startswith("DEVANAGARI VOWEL SIGN ")


# A page of real Hindi read by any OCR engine carries a few stray viramas and orphaned
# matras: on a 24-page public set every page had between one and seven of them, including
# pages with a 0.02 character error rate. Failing a page on a single defect therefore fails
# every page and tells a reader nothing. The structural verdict is a rate instead, and the
# ceiling is a noise control, not a detector: at 0.5 percent of letters it clears the
# cleanest pages and still flags four of the six worst ones on that set.
MAX_DEFECT_RATE = 0.005


def check(text: str, expected_devanagari_ratio: Optional[float] = None,
          max_defect_rate: float = MAX_DEFECT_RATE) -> dict:
    """Check NFC text; offsets index that normalized string."""
    text = ud.normalize("NFC", text)
    orphaned, stray, replacements = [], [], []
    for index, char in enumerate(text):
        if matra(char):
            start = index - 1
            while start >= 0 and matra(text[start]):
                start -= 1
            if start >= 0 and text[start] == NUKTA:
                start -= 1
            if start < 0 or not consonant(text[start]):
                orphaned.append(index)
        if char == VIRAMA:
            start = index - 1
            if start >= 0 and text[start] == NUKTA:
                start -= 1
            end = index + 1
            if end < len(text) and text[end] in JOINERS:
                end += 1
                valid_end = end < len(text) and consonant(text[end])
            else:
                valid_end = end == len(text) or not (
                    ud.category(text[end]).startswith("M")
                    or (ud.name(text[end], "").startswith("DEVANAGARI") and not consonant(text[end])
                        and ud.category(text[end]).startswith("L"))
                )
            if start < 0 or not consonant(text[start]) or not valid_end:
                stray.append(index)
        if char == "\ufffd":
            replacements.append(index)

    letters = [char for char in text if ud.category(char).startswith("L")]
    ratio = (sum(ud.name(char, "").startswith("DEVANAGARI") for char in letters)
             / len(letters)) if letters else None
    ratio_evaluated = ratio is not None and expected_devanagari_ratio is not None
    checks = {
        "orphaned_matras": {"passed": not orphaned, "offsets": orphaned},
        "stray_viramas": {"passed": not stray, "offsets": stray},
        "replacement_characters": {"passed": not replacements, "offsets": replacements},
        "nonempty": {"passed": bool(text.strip())},
        "script_ratio": {
            "passed": abs(ratio - expected_devanagari_ratio) <= 0.35 if ratio_evaluated else None,
            "observed": ratio, "expected": expected_devanagari_ratio, "tolerance": 0.35,
        },
    }
    defects = len(orphaned) + len(stray)
    rate = defects / len(letters) if letters else (1.0 if defects else 0.0)
    structural = rate <= max_defect_rate
    checks["structural_defect_rate"] = {"passed": structural, "defects": defects,
                                        "letters": len(letters), "rate": round(rate, 4),
                                        "maximum": max_defect_rate}
    passed = all(item["passed"] is not False for name, item in checks.items()
                 if name not in ("orphaned_matras", "stray_viramas"))
    return {"passed": passed and structural, "checks": checks}


def classify(text: str, legacy_font: bool = False) -> tuple[str, Optional[str]]:
    if not text.strip():
        return "empty", None
    has_devanagari = any(ud.category(char).startswith("L") and
                         ud.name(char, "").startswith("DEVANAGARI") for char in text)
    if legacy_font and not has_devanagari:
        return "suspicious", "heuristic: legacy font name with no Devanagari Unicode"
    if any(ud.category(char) == "Co" for char in text):
        return "suspicious", "heuristic: private-use characters"
    if not has_devanagari and re.search(r"[a-z][A-Z][a-z]", text) and re.search(r"[;\[\]{}~]", text):
        return "suspicious", "heuristic: ASCII patterns resembling legacy Devanagari mapping"
    for name, result in check(text)["checks"].items():
        if result["passed"] is False:
            return "suspicious", f"heuristic: {name.replace('_', ' ')}"
    return "usable", None


def intersection(a: Box, b: Box) -> Box:
    return max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])


def area(box: Box) -> int:
    return max(0, box[2] - box[0]) * max(0, box[3] - box[1])


PAGE_MARGIN = 0.2
MIN_PAGE_RASTER_COVERAGE = 0.35
MIN_BODY_RASTER_COVERAGE = 0.5
MIN_TEXT_OVERLAP = 0.5
MIN_BODY_TEXT_CHARACTERS = 4


def native_coverage(page, usable_regions) -> tuple[str, tuple]:
    """Return the coverage decision and raster regions likely to contain a scan."""
    if page.inspection_error is not None:
        return "native_inspection_failed", ()
    if not page.native_text.strip():
        return "no_native_text", ()
    if not usable_regions:
        return "unusable_native_text", ()

    _, _, width, height = page.frame
    # Display pixels include the PDF rotate flag. The reading-axis margins
    # rotate with the content, so use the horizontal axis on quarter turns.
    if page.rotation in (90, 270):
        margin = round(width * PAGE_MARGIN)
        body = (margin, 0, width - margin, height)
    else:
        margin = round(height * PAGE_MARGIN)
        body = (0, margin, width, height - margin)

    body_text = [region for region in usable_regions
                 if area(intersection(region.box, body)) >= MIN_TEXT_OVERLAP * area(region.box)
                 and sum(ud.category(char)[0] in "LMN" for line in region.lines for char in line.text)
                 >= MIN_BODY_TEXT_CHARACTERS]
    uncovered = tuple(
        raster for raster in page.regions
        if raster.kind == "image"
        and area(raster.box) >= MIN_PAGE_RASTER_COVERAGE * area(page.frame)
        and area(intersection(raster.box, body)) >= MIN_BODY_RASTER_COVERAGE * area(body)
        and not any(area(intersection(text.box, raster.box)) >= MIN_TEXT_OVERLAP * area(text.box)
                    for text in body_text)
    )
    if uncovered or any(region.status == "suspicious" for region in page.regions):
        return "incomplete_native_text", uncovered
    return "usable_native", ()
