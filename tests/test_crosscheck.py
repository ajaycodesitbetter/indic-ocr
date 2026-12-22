from pathlib import Path

import pytest

from indic_ocr.crosscheck import CrosscheckUnavailable, DevanagariRecognizer, agreement

MODEL_DIR = Path(__file__).resolve().parents[1] / "crosscheck-model"


def test_identical_readings_agree_completely():
    assert agreement("गोदान : 167", "गोदान : 167") == 1.0


def test_normalization_does_not_count_as_disagreement():
    assert agreement("क़िताब", "क़िताब") == 1.0


def test_one_empty_reading_has_no_agreement():
    assert agreement("गोदान", "") == 0.0
    assert agreement("", "गोदान") == 0.0
    assert agreement("", "") == 1.0


def test_agreement_falls_with_edit_distance():
    assert agreement("रामायण", "रामायन") == pytest.approx(1 - 1 / 6)
    assert agreement("रामायण", "सीतायन") == pytest.approx(1 - 4 / 6)


def test_missing_model_is_reported_not_crashed(tmp_path):
    with pytest.raises(CrosscheckUnavailable):
        DevanagariRecognizer(tmp_path)


@pytest.mark.skipif(not (MODEL_DIR / "inference.onnx").is_file(),
                    reason="crosscheck-model/ is not present (see indic_ocr/crosscheck.py)")
def test_recognizer_reads_a_line():
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (320, 96), "white")
    ImageDraw.Draw(image).text((8, 32), "हिन्दी", fill="black")
    recognizer = DevanagariRecognizer(MODEL_DIR)
    assert recognizer.read_line(image) != ""


class StubRecognizer:
    """Stands in for the ONNX recognizer so the wiring can be tested without the model."""

    def __init__(self, text: str = "completely different words"):
        self.text = text

    def read_page(self, page, lines):
        return self.text


def _page_image(path):
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (400, 200), "white")
    ImageDraw.Draw(image).text((20, 80), "Hindi page", fill="black")
    image.save(path)
    return path


def test_a_page_gets_a_verdict_and_a_warning_when_the_engines_disagree(tmp_path):
    from indic_ocr.cascade import pages

    source = _page_image(tmp_path / "page.png")
    page = next(iter(pages(source, crosscheck=StubRecognizer())))
    assert "crosscheck" in page
    assert page["crosscheck"]["flagged"] is True
    assert any("second engine disagrees" in warning for warning in page["warnings"])


def test_a_pdf_page_gets_a_verdict_too(tmp_path):
    # A rendered PDF page is closed when the page resources are released, so the second engine
    # has to read it while they are still open. Without that it silently never ran on PDFs.
    from PIL import Image

    from indic_ocr.cascade import pages

    source = tmp_path / "page.pdf"
    Image.new("RGB", (400, 200), "white").save(source, "PDF", resolution=300.0)
    page = next(iter(pages(source, crosscheck=StubRecognizer())))
    assert "crosscheck" in page
    assert page["crosscheck"]["flagged"] is True


def test_no_verdict_when_the_second_engine_is_off(tmp_path):
    from indic_ocr.cascade import pages

    source = _page_image(tmp_path / "page.png")
    page = next(iter(pages(source)))
    assert "crosscheck" not in page
