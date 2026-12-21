"""The structural gate: a rate, not a verdict on a single defect."""

from indic_ocr.quality import check

LONG_CLEAN = ("गांव के लोग बैठे थे और बातें कर रहे थे। " * 40)


def test_a_single_defect_in_a_page_of_text_passes():
    # One misread conjunct in a page of Hindi used to fail the whole page.
    text = LONG_CLEAN[:1200] + "मुख्िया" + LONG_CLEAN[:1200]
    result = check(text)
    assert result["checks"]["stray_viramas"]["passed"] is False
    # one misread conjunct trips both checks, which is why the count is two
    assert result["checks"]["structural_defect_rate"]["defects"] == 2
    assert result["passed"] is True


def test_many_defects_in_short_text_fail():
    result = check("ि ् ि ् ि")
    assert result["checks"]["structural_defect_rate"]["rate"] > result["checks"]["structural_defect_rate"]["maximum"]
    assert result["passed"] is False


def test_the_ceiling_is_adjustable():
    text = LONG_CLEAN[:1200] + "मुख्िया" + LONG_CLEAN[:1200]
    assert check(text, max_defect_rate=0.0)["passed"] is False
    assert check(text, max_defect_rate=0.5)["passed"] is True


def test_clean_text_passes_and_reports_zero():
    result = check(LONG_CLEAN)
    assert result["passed"] is True
    assert result["checks"]["structural_defect_rate"]["defects"] == 0
    assert result["checks"]["structural_defect_rate"]["rate"] == 0.0
