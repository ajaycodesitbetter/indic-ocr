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
