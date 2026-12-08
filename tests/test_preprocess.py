import json

import numpy as np
from PIL import Image, ImageDraw

from indic_ocr.cli import main
from indic_ocr.engines import Line, Tesseract
from indic_ocr.preprocess import clean_scan, estimate_skew, flatten_illumination, uneven_lighting


def text_page(size=(900, 1200)):
    page = Image.new("L", size, 255)
    draw = ImageDraw.Draw(page)
    for row in range(25):
        y = 80 + row * 38
        x = 80
        while x < size[0] - 120:
            width = 20 + (row * 7 + x) % 60
            draw.rectangle([x, y, x + width, y + 14], fill=30)
            x += width + 14
    return page


def shaded(page):
    h, w = page.size[1], page.size[0]
    xx = np.mgrid[0:h, 0:w][1].astype(np.float32)
    light = 1.0 - 0.6 * xx / w
    return Image.fromarray((np.asarray(page, dtype=np.float32) * light).astype(np.uint8))


def test_skew_is_detected_and_removed():
    page = text_page()
    assert estimate_skew(np.asarray(page)) == 0.0
    for degrees in (8, -8, 3, 12):
        angle = estimate_skew(np.asarray(page.rotate(degrees, fillcolor=255)))
        assert abs(angle + degrees) < 0.6, (degrees, angle)


def test_clean_page_is_returned_untouched():
    page = text_page()
    assert clean_scan(page) is page


def test_blank_page_is_not_rotated():
    blank = Image.new("L", (600, 800), 255)
    assert estimate_skew(np.asarray(blank)) == 0.0
    assert clean_scan(blank) is blank


def test_uneven_lighting_is_flattened():
    page = shaded(text_page())
    gray = np.asarray(page)
    assert uneven_lighting(gray) > 0.3
    flat = flatten_illumination(gray)
    paper = flat[:, -60:]  # the dark end of the gradient is now as white as the rest
    assert np.percentile(paper, 50) > 230


def test_cleanup_is_used_for_whole_page_reads(tmp_path, monkeypatch):
    source = tmp_path / "scan.png"
    text_page().rotate(8, fillcolor=255).save(source)
    seen = []

    def recognize(self, image, dpi, origin):
        seen.append(np.asarray(image))
        return [Line("text", (0, 0, 10, 10), 90.0)]

    monkeypatch.setattr(Tesseract, "prepare", lambda self: None)
    monkeypatch.setattr(Tesseract, "recognize", recognize)
    assert main(["run", str(source), "--out", str(tmp_path / "a")]) == 0
    assert main(["run", str(source), "--out", str(tmp_path / "b"), "--no-preprocess"]) == 0
    straight, original = seen
    assert not np.array_equal(straight, original)
    assert original.shape == straight.shape


def test_blank_page_fails_loudly(tmp_path, monkeypatch, capsys):
    source = tmp_path / "blank.png"
    Image.new("L", (200, 200), 255).save(source)
    monkeypatch.setattr(Tesseract, "prepare", lambda self: None)
    monkeypatch.setattr(Tesseract, "recognize", lambda *args: [])
    out = tmp_path / "out"
    assert main(["run", str(source), "--out", str(out)]) == 2
    assert "WARNING (indic-ocr): no text found on this page" in (out / "document.md").read_text(encoding="utf-8")
    assert "WARNING" in capsys.readouterr().err
    page = json.loads((out / "page-0001.json").read_text(encoding="utf-8"))
    assert page["warnings"] == ["no text found on this page"]


def test_gate_failure_fails_loudly(tmp_path, monkeypatch):
    source = tmp_path / "bad.png"
    text_page().save(source)
    monkeypatch.setattr(Tesseract, "prepare", lambda self: None)
    monkeypatch.setattr(Tesseract, "recognize", lambda *args: [Line("\u093e\u093e", (0, 0, 10, 10), 90.0)])
    out = tmp_path / "out"
    assert main(["run", str(source), "--out", str(out)]) == 2
    page = json.loads((out / "page-0001.json").read_text(encoding="utf-8"))
    assert any("quality gate failed" in warning for warning in page["warnings"])
    assert "WARNING (indic-ocr): quality gate failed" in (out / "document.md").read_text(encoding="utf-8")


def test_good_page_exits_zero_without_warning(tmp_path, monkeypatch):
    source = tmp_path / "ok.png"
    text_page().save(source)
    monkeypatch.setattr(Tesseract, "prepare", lambda self: None)
    monkeypatch.setattr(Tesseract, "recognize", lambda *args: [Line("Hello world", (0, 0, 10, 10), 95.0)])
    out = tmp_path / "out"
    assert main(["run", str(source), "--out", str(out)]) == 0
    assert "WARNING" not in (out / "document.md").read_text(encoding="utf-8")
