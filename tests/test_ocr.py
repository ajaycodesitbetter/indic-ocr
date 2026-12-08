from contextlib import closing
from ctypes import c_ushort
import json
import os
from pathlib import Path
import subprocess
import sys
from importlib.metadata import distribution

import pytest

from PIL import Image
import pypdfium2 as pdfium
import pypdfium2.raw as raw

from indic_ocr import cascade
from indic_ocr.cli import main
from indic_ocr.engines import Line, Tesseract, TierUnavailable, VLMTier, parse_tsv
from indic_ocr.pdf import PDFPage, Region, classify
from indic_ocr.quality import check, native_coverage


def test_runtime_imports(tmp_path):
    result = subprocess.run(
        [sys.executable, "-I", "-c",
         "from importlib.metadata import distribution; distribution('indic-ocr'); "
         "from indic_ocr import cascade, cli, engines, eval, pdf, quality"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_installed_console_entry_point(tmp_path):
    script = Path(sys.executable).with_name("indic-ocr")
    assert script.is_file(), "Install indic-ocr into the test environment first"
    entry = next(entry for entry in distribution("indic-ocr").entry_points
                 if (entry.group, entry.name) == ("console_scripts", "indic-ocr"))
    assert entry.value == "indic_ocr.cli:main"
    result = subprocess.run(
        [sys.executable, "-I", str(script), "--help"], cwd=tmp_path,
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "usage: indic-ocr" in result.stdout


def make_pdf(path, **page_options):
    make_pdf_pages(path, [page_options])


def make_pdf_pages(path, page_options):
    with pdfium.PdfDocument.new() as document:
        for options in page_options:
            add_pdf_page(document, **options)
        document.save(path)


def add_pdf_page(document, *, header="", scan=None, rotation=0, size=(144, 144),
                 text_position=(12, 117), image_size=(118, 90), image_origin=(12, 12)):
    with closing(document.new_page(*size)) as page:
        page.set_rotation(rotation)
        if header:
            text = pdfium.PdfObject(
                raw.FPDFPageObj_NewTextObj(document, b"Helvetica", 12),
                pdf=document,
            )
            encoded = header.encode("utf-16-le") + b"\x00\x00"
            wide_text = (c_ushort * (len(encoded) // 2)).from_buffer_copy(encoded)
            assert raw.FPDFText_SetText(text, wide_text)
            text.set_matrix(pdfium.PdfMatrix().translate(*text_position))
            page.insert_obj(text)
        if scan:
            image = pdfium.PdfImage.new(document)
            with Image.open(scan) as source, closing(pdfium.PdfBitmap.from_pil(source)) as bitmap:
                image.set_bitmap(bitmap)
            image.set_matrix(pdfium.PdfMatrix().scale(*image_size).translate(*image_origin))
            page.insert_obj(image)
        page.gen_content()


def test_native_pdf_cli(tmp_path, monkeypatch):
    def unexpected(*args):
        raise AssertionError("native extraction should skip OCR")

    monkeypatch.setattr(Tesseract, "prepare", unexpected)
    source = tmp_path / "native.PDF"
    make_pdf(source, header="Readable English")
    out = tmp_path / "out"
    assert main(["run", str(source), "--out", str(out)]) == 0
    page = json.loads((out / "page-0001.json").read_text())
    assert page["text"] == "Readable English"
    assert page["lines"][0]["tier"] == 0
    assert page["regions"][0]["selected"]["gate"]["passed"]
    assert len(page["regions"][0]["attempts"]) == 1
    assert page["width"] == page["height"] == 600
    assert "Readable English" in (out / "document.md").read_text()


def test_mixed_pdf_routes_image_region(tmp_path, monkeypatch):
    source, scan = tmp_path / "mixed.pdf", tmp_path / "scan.png"
    Image.new("L", (80, 60), "white").save(scan)
    make_pdf(source, header="Header", scan=scan)

    def recognize(self, crop, dpi, origin):
        assert crop.size == (492, 375)
        assert dpi == 300
        x, y = origin
        return [Line("हिन्दी", (x, y, x + 20, y + 10))]

    monkeypatch.setattr(Tesseract, "prepare", lambda self: None)
    monkeypatch.setattr(Tesseract, "recognize", recognize)
    result, = cascade.pages(source)
    assert result["text"] == "Header\nहिन्दी"
    assert [line["tier"] for line in result["lines"]] == [0, 1]
    assert [region["triage"] for region in result["regions"]] == ["usable", "empty"]


def test_scan_and_missing_binary(tmp_path, monkeypatch, capsys):
    source, scan = tmp_path / "scanned.pdf", tmp_path / "scan.png"
    Image.new("L", (80, 60), "white").save(scan)
    make_pdf(source, scan=scan)
    monkeypatch.setattr("indic_ocr.engines.shutil.which", lambda _: None)
    output = tmp_path / "out"
    assert main(["run", str(source), "--out", str(output)]) == 2  # no text: loud failure
    assert "WARNING (indic-ocr): no text found" in (output / "document.md").read_text(encoding="utf-8")
    page = json.loads((output / "page-0001.json").read_text())
    region, = page["regions"]
    assert region["box"] == [0, 0, 600, 600]
    assert region["selected"] is None
    assert [attempt["status"] for attempt in region["attempts"]] == ["skipped", "skipped"]
    assert page["routing"]["status"] == "skipped"
    assert "Tesseract executable is missing" in capsys.readouterr().err


def test_missing_hin_skips_pdf_ocr_and_preserves_native_text(tmp_path, monkeypatch, capsys):
    source, scan = tmp_path / "mixed.pdf", tmp_path / "scan.png"
    with Image.new("L", (80, 60), "white") as image:
        image.save(scan)
    make_pdf(source, header="7", scan=scan)
    monkeypatch.setattr("indic_ocr.engines.shutil.which", lambda _: "fake-tesseract")
    monkeypatch.setattr(Tesseract, "_run", lambda self, *args: "List of languages (1):\neng\n")
    out = tmp_path / "out"
    assert main(["run", str(source), "--out", str(out)]) == 0
    page = json.loads((out / "page-0001.json").read_text(encoding="utf-8"))
    assert page["text"] == "7"
    assert page["lines"][0]["engine"] == "pdfium"
    assert (out / "document.md").read_text(encoding="utf-8") == "## Page 1\n\n7\n"
    assert page["routing"]["status"] == "skipped"
    assert "traineddata missing: hin" in page["routing"]["error"]
    assert "tesseract skipped: " in capsys.readouterr().err


def test_missing_hin_or_empty_fallback_retains_ocr(tmp_path, monkeypatch):
    source = tmp_path / "image.png"
    Image.new("L", (30, 40), "white").save(source)
    monkeypatch.setattr("indic_ocr.engines.shutil.which", lambda _: "fake-tesseract")
    monkeypatch.setattr(Tesseract, "_run", lambda self, *args: "List of languages (1):\neng\n")
    result, = cascade.pages(source)
    assert "traineddata missing: hin" in result["regions"][0]["attempts"][0]["message"]

    monkeypatch.setattr(Tesseract, "prepare", lambda self: None)
    monkeypatch.setattr(Tesseract, "recognize", lambda *args: [Line("ि", (2, 3, 4, 5))])

    class EmptyVLM(VLMTier):
        def recognize(self, image, dpi, origin):
            return []

    result, = cascade.pages(source, vlm=EmptyVLM())
    assert result["text"] == "ि"
    assert not result["regions"][0]["selected"]["gate"]["passed"]


def test_successful_vlm_escalation_and_weak_legacy_heuristic(tmp_path, monkeypatch):
    source = tmp_path / "legacy.pdf"
    make_pdf(source, header="fgUnh;")
    monkeypatch.setattr(Tesseract, "prepare", lambda self: None)
    monkeypatch.setattr(Tesseract, "recognize", lambda *args: (_ for _ in ()).throw(
        subprocess.TimeoutExpired("tesseract", 90)))

    class FakeVLM(VLMTier):
        def recognize(self, image, dpi, origin):
            return [Line("हिन्दी")]

    result, = cascade.pages(source, vlm=FakeVLM())
    assert result["text"] == "हिन्दी"
    assert result["lines"][0]["box"] is None
    assert result["regions"][0]["triage"] == "suspicious"
    assert result["regions"][0]["attempts"][1]["status"] == "failed"
    assert classify("abc", legacy_font=True)[0] == "suspicious"
    assert classify("क", legacy_font=True)[0] == "usable"
    assert classify("\ue001")[0] == "suspicious"
    assert classify(" \n")[0] == "empty"


def test_tsv_uses_word_union_and_page_offset():
    tsv = ("level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
           "5\t1\t1\t1\t1\t1\t10\t30\t4\t5\t90\tहिन्दी\n"
           "5\t1\t1\t1\t1\t2\t18\t31\t9\t3\t93\tEnglish\n"
           "5\t1\t1\t2\t1\t1\t10\t40\t7\t4\t91\t\"Yes\"\n")
    lines = parse_tsv(tsv, (2, 5))
    assert lines == [
        Line("हिन्दी English", (12, 35, 29, 40)), Line('\"Yes\"', (12, 45, 19, 49)),
    ]
    assert [line.conf for line in lines] == [91.5, 91]


def test_tesseract_chooses_higher_confidence_for_overlapping_lines(monkeypatch):
    header = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
    mixed = header + (
        "5\t1\t1\t1\t1\t1\t0\t0\t100\t10\t95\tहिन्दी\n"
        "5\t1\t1\t1\t2\t1\t0\t20\t100\t10\t60\t0000\n"
        "5\t1\t1\t1\t3\t1\t0\t40\t100\t10\t70\tBoundary\n"
        "5\t1\t1\t1\t4\t1\t0\t60\t100\t10\t80\tTie\n"
    )
    english = header + (
        "5\t1\t1\t1\t1\t1\t0\t0\t100\t10\t99\tgarbled\n"
        "5\t1\t1\t1\t2\t1\t1\t20\t49\t10\t70.5\tPage\n"
        "5\t1\t1\t1\t2\t2\t51\t20\t49\t10\t90.5\t1\n"
        "5\t1\t1\t1\t3\t1\t0\t40\t50\t10\t99\tHalf\n"
        "5\t1\t1\t1\t4\t1\t0\t60\t100\t10\t80\tEqual\n"
        "5\t1\t1\t1\t5\t1\t0\t80\t100\t10\t99\tUnmatched\n"
    )
    calls = []

    def run(self, *args):
        calls.append(args)
        return {"hin+eng": mixed, "eng": english}[args[3]]

    monkeypatch.setattr(Tesseract, "prepare", lambda self: None)
    monkeypatch.setattr(Tesseract, "_run", run)
    with Image.new("L", (100, 100), "white") as image:
        lines = Tesseract().recognize(image, 300, (5, 7))

    assert calls == [
        (calls[0][0], "stdout", "-l", language, "--dpi", "300", "tsv")
        for language in ("hin+eng", "eng")
    ]
    assert [line.text for line in lines] == ["हिन्दी", "Page 1", "Boundary", "Tie"]
    assert [line.conf for line in lines] == [95, 80.5, 70, 80]
    assert lines[1].box == (6, 27, 105, 37)


def test_structural_checks():
    assert check("क्\u200dष क् क़ी Hindi")["passed"]
    result = check("ि ् \ufffd English", expected_devanagari_ratio=0.8)
    assert not result["passed"]
    for key in ("orphaned_matras", "stray_viramas", "replacement_characters", "script_ratio"):
        assert result["checks"][key]["passed"] is False
    assert check("English")["checks"]["script_ratio"]["passed"] is None


def test_rotated_pdf_crop_and_boxes(tmp_path, monkeypatch):
    source, scan = tmp_path / "rotated.pdf", tmp_path / "scan.png"
    Image.new("L", (80, 60), "white").save(scan)
    make_pdf(source, header="Header", scan=scan, rotation=90)
    calls = []

    def recognize(self, crop, dpi, origin):
        calls.append((crop.size, dpi, origin))
        x, y = origin
        return [Line("स्कैन", (x, y, x + 20, y + 10))]

    monkeypatch.setattr(Tesseract, "prepare", lambda self: None)
    monkeypatch.setattr(Tesseract, "recognize", recognize)
    result, = cascade.pages(source)
    assert calls == [((375, 492), 300, (50, 50))]
    assert {line["text"] for line in result["lines"]} == {"Header", "स्कैन"}


def test_failed_escalation_keeps_suspicious_native_text(tmp_path, monkeypatch):
    source = tmp_path / "legacy.pdf"
    make_pdf(source, header="fgUnh;")
    monkeypatch.setattr("indic_ocr.engines.shutil.which", lambda _: None)
    result, = cascade.pages(source)
    assert result["text"] == "fgUnh;"
    assert result["lines"][0]["tier"] == 0
    region, = result["regions"]
    assert region["triage"] == "suspicious"
    assert [attempt["status"] for attempt in region["attempts"]] == ["completed", "skipped", "skipped"]


def make_unicode_pdf(path, text):
    # A minimal Type 1 font with an explicit Unicode map exercises PDFium's
    # extraction without any system Hindi font or PDF generation dependency.
    codes = "".join(char if char.isascii() else chr(33 + i)
                    for i, char in enumerate(text))
    mappings = "\n".join(f"<{ord(code):02x}> <{ord(char):04x}>"
                         for code, char in dict(zip(codes, text)).items())

    def stream(content):
        return f"<< /Length {len(content)} >>\nstream\n{content}\nendstream"

    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 144 144] "
        "/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode 6 0 R >>",
        stream(f"BT /F1 12 Tf 12 70 Td <{codes.encode('ascii').hex()}> Tj ET"),
        stream("/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
               "/CMapName /Fixture def\n/CMapType 2 def\n"
               "1 begincodespacerange\n<00> <ff>\nendcodespacerange\n"
               f"{len(dict(zip(codes, text)))} beginbfchar\n{mappings}\nendbfchar\n"
               "endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend"),
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n{obj}\nendobj\n".encode("ascii"))
    xref = len(pdf)
    pdf.extend(("xref\n0 7\n0000000000 65535 f \n"
                + "".join(f"{offset:010} 00000 n \n" for offset in offsets)
                + f"trailer\n<< /Size 7 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n")
               .encode("ascii"))
    path.write_bytes(pdf)


@pytest.mark.parametrize("text", ["भारत", "English", "भारत English", "X"])
def test_native_pdf_routing(tmp_path, monkeypatch, text):
    path = tmp_path / "native.pdf"
    make_unicode_pdf(path, text)
    monkeypatch.setattr(Tesseract, "prepare", lambda self: pytest.fail("Native page invoked OCR"))
    page, = cascade.pages(path)
    assert page["text"] == text
    assert page["routing"] == {
        "route": "native", "reason": "usable_native", "status": "completed", "error": None,
    }


@pytest.mark.parametrize("position,rotation", [((20, 65), 0), ((20, 65), 90)])
def test_readable_body_over_large_illustration(tmp_path, monkeypatch, position, rotation):
    path, scan = tmp_path / "overlay.pdf", tmp_path / "picture.png"
    Image.new("L", (80, 60), "white").save(scan)
    make_pdf(path, header="Readable body words", scan=scan, rotation=rotation,
             text_position=position)
    monkeypatch.setattr(Tesseract, "prepare", lambda self: pytest.fail("Readable overlay invoked OCR"))
    page, = cascade.pages(path)
    assert page["text"] == "Readable body words"
    assert page["routing"]["route"] == "native"


@pytest.mark.parametrize("text,reason", [
    ("भारत", "usable_native"),
    ("शक्ति", "usable_native"),
    ("क्२३", "usable_native"),
    ("क्। ", "incomplete_native_text"),
])
def test_native_coverage_counts_letters_marks_and_numbers(text, reason):
    box = (10, 40, 40, 50)
    native = Region(box, "usable", (Line(text, box),))
    scan = Region((0, 20, 100, 80), kind="image")
    page = PDFPage(1, (100, 100), 0, 1, (0, 0, 100, 100), (native, scan))
    assert native_coverage(page, (native,))[0] == reason


def test_pdf_render_closes_bitmap_before_yielding_independent_raster(monkeypatch):
    with pdfium.PdfDocument.new() as document, closing(document.new_page(20, 20)) as page:
        bitmaps = []
        original_render = page.render

        def render(**kwargs):
            bitmap = original_render(**kwargs)
            bitmaps.append(bitmap)
            return bitmap

        monkeypatch.setattr(page, "render", render)
        with cascade._render_pdf(page, 1) as raster:
            bitmap, = bitmaps
            assert bitmap.raw is None
            bitmap.buffer[0] = 0
            assert raster.getpixel((0, 0)) == 255
        with pytest.raises(ValueError, match="closed image"):
            raster.getpixel((0, 0))


def test_pdf_routes_in_cli_order_and_continues_after_failure(tmp_path, monkeypatch, capsys):
    source, scan = tmp_path / "mixed.pdf", tmp_path / "scan.png"
    Image.new("L", (80, 60), "white").save(scan)
    make_pdf_pages(source, [
        {"header": "Readable English"}, {"header": "7", "scan": scan},
        {"header": "fgUnh;"}, {},
    ])
    calls = []

    def recognize(self, image, dpi, origin):
        calls.append(image.size)
        if len(calls) == 1:
            raise RuntimeError("injected OCR failure")
        if len(calls) == 2:
            return [Line("भारत English", (0, 0, 70, 20))]
        return []

    monkeypatch.setattr(Tesseract, "prepare", lambda self: None)
    monkeypatch.setattr(Tesseract, "recognize", recognize)
    out = tmp_path / "out"
    assert main(["run", str(source), "--out", str(out)]) == 2  # failed and empty pages flag the run
    files = sorted(out.glob("page-*.json"))
    assert [file.name for file in files] == [f"page-{i:04d}.json" for i in range(1, 5)]
    pages = [json.loads(file.read_text(encoding="utf-8")) for file in files]
    assert [page["page"] for page in pages] == [1, 2, 3, 4]
    assert [page["routing"]["route"] for page in pages] == ["native", "ocr", "ocr", "ocr"]
    assert [page["routing"]["reason"] for page in pages] == [
        "usable_native", "incomplete_native_text", "unusable_native_text", "no_native_text",
    ]
    assert [page["routing"]["status"] for page in pages] == [
        "completed", "failed", "completed", "completed",
    ]
    assert "injected OCR failure" in pages[1]["routing"]["error"]
    assert pages[1]["text"] == "7"
    assert pages[1]["lines"][0]["tier"] == 0
    assert pages[1]["regions"][-1]["attempts"][-1]["status"] == "skipped"
    assert pages[2]["lines"][0]["engine"] == "tesseract"
    assert pages[3]["text"] == ""
    assert pages[3]["routing"]["error"] is None
    assert "भारत English" in files[2].read_text(encoding="utf-8")
    markdown = (out / "document.md").read_text(encoding="utf-8")
    warn2 = ("> **WARNING (indic-ocr): OCR step failed: tesseract failed: injected OCR failure. "
             "Check this page by hand.**\n\n")
    warn4 = "> **WARNING (indic-ocr): no text found on this page. Check this page by hand.**\n\n"
    assert markdown == ("## Page 1\n\nReadable English\n\n---\n\n## Page 2\n\n" + warn2 + "7\n"
                        "\n---\n\n## Page 3\n\nभारत English\n\n---\n\n## Page 4\n\n" + warn4 + "\n")
    assert "page 2:" in capsys.readouterr().err
    assert calls == [(492, 375), (600, 600), (600, 600)]


def test_small_illustration_does_not_trigger_ocr(tmp_path, monkeypatch):
    path, scan = tmp_path / "illustrated.pdf", tmp_path / "picture.png"
    Image.new("L", (80, 60), "white").save(scan)
    make_pdf(path, header="Title", scan=scan, size=(400, 400), text_position=(20, 380))
    monkeypatch.setattr(Tesseract, "prepare", lambda self: pytest.fail("Illustration invoked OCR"))
    page, = cascade.pages(path)
    assert page["routing"]["route"] == "native"
    assert page["text"] == "Title"


def test_pdf_inspection_error_falls_back_to_ocr(tmp_path, monkeypatch):
    path = tmp_path / "inspection.pdf"
    make_pdf(path, header="English")

    def fail(self):
        raise pdfium.PdfiumError("inspection error")

    monkeypatch.setattr(pdfium.PdfPage, "get_textpage", fail)
    monkeypatch.setattr(Tesseract, "prepare", lambda self: None)
    monkeypatch.setattr(Tesseract, "recognize", lambda *args: [Line("Recovered")])
    page, = cascade.pages(path)
    assert page["text"] == "Recovered"
    assert page["routing"] == {
        "route": "ocr", "reason": "native_inspection_failed", "status": "completed", "error": None,
    }


def test_unreadable_pdf_page_is_fatal(tmp_path, monkeypatch, capsys):
    path = tmp_path / "unreadable.pdf"
    make_pdf(path, header="English")

    def fail(self, index):
        raise pdfium.PdfiumError("cannot load page")

    monkeypatch.setattr(pdfium.PdfDocument, "__getitem__", fail)
    assert main(["run", str(path), "--out", str(tmp_path / "out")]) == 1
    assert "page 1:" in capsys.readouterr().err


def test_fatal_invalid_pdf_and_output_path(tmp_path, capsys):
    path = tmp_path / "invalid.pdf"
    path.write_text("invalid PDF")
    assert main(["run", str(path), "--out", str(tmp_path / "out")]) == 1
    assert "invalid.pdf" in capsys.readouterr().err

    make_pdf(path, header="English")
    blocked = tmp_path / "blocked"
    blocked.write_text("file")
    assert main(["run", str(path), "--out", str(blocked)]) == 1
    assert "blocked" in capsys.readouterr().err


def test_image_cli_preserves_schema(tmp_path, monkeypatch):
    source = tmp_path / "source.png"
    Image.new("L", (30, 40), "white").save(source)
    monkeypatch.setattr(Tesseract, "prepare", lambda self: None)
    monkeypatch.setattr(Tesseract, "recognize", lambda *args: [Line("English", (1, 2, 25, 15))])
    out = tmp_path / "out"
    assert main(["run", str(source), "--out", str(out)]) == 0
    page = json.loads((out / "page-0001.json").read_text(encoding="utf-8"))
    assert "routing" not in page
    assert page["lines"] == [{"text": "English", "box": [1, 2, 25, 15],
                              "engine": "tesseract", "tier": 1}]
    assert page["regions"][0]["selected"]["tier"] == 1
    assert (out / "document.md").read_text(encoding="utf-8") == "## Page 1\n\nEnglish\n"


def test_large_page_is_bounded_before_render_and_remaps_boxes(tmp_path, monkeypatch):
    from indic_ocr.pdf import MAX_PIXELS

    path, scan = tmp_path / "large.pdf", tmp_path / "scan.png"
    Image.new("L", (80, 60), "white").save(scan)
    make_pdf(path, size=(4000, 2000), header="7", text_position=(100, 1940),
             scan=scan, image_size=(3500, 1500), image_origin=(200, 250))
    original_render = pdfium.PdfPage.render
    rasters = []

    def render(self, *, scale, **kwargs):
        from math import ceil

        width, height = (ceil(dimension * scale) for dimension in self.get_size())
        assert width * height <= MAX_PIXELS
        rasters.append((width, height, scale))
        return original_render(self, scale=scale, **kwargs)

    def recognize(self, image, dpi, origin):
        width, height, scale = rasters[0]
        assert image.size == (round(width * 3700 / 4000) - round(width * 200 / 4000),
                              round(height * 1750 / 2000) - round(height * 250 / 2000))
        assert origin == (round(width * 200 / 4000), round(height * 250 / 2000))
        assert abs(dpi - 72 * scale) < 1
        x, y = origin
        return [Line("Scan", (x + 5, y + 7, x + 40, y + 20))]

    monkeypatch.setattr(pdfium.PdfPage, "render", render)
    monkeypatch.setattr(Tesseract, "prepare", lambda self: None)
    monkeypatch.setattr(Tesseract, "recognize", recognize)
    page, = cascade.pages(path)
    (width, height, scale), = rasters
    assert 0 < scale < 300 / 72
    assert (page["width"], page["height"]) == (width, height)
    assert page["routing"]["status"] == "completed"
    x, y = page["regions"][-1]["box"][:2]
    assert page["lines"][-1]["box"] == (x + 5, y + 7, x + 40, y + 20)


def test_streaming_releases_page_before_opening_next(tmp_path, monkeypatch):
    path = tmp_path / "serial.pdf"
    make_pdf_pages(path, [{}, {}])
    opened = []
    original_open = pdfium.PdfDocument.__getitem__

    def open_page(self, index):
        assert not opened or opened[-1].raw is None
        page = original_open(self, index)
        opened.append(page)
        return page

    monkeypatch.setattr(pdfium.PdfDocument, "__getitem__", open_page)
    monkeypatch.setattr(Tesseract, "prepare", lambda self: None)
    monkeypatch.setattr(Tesseract, "recognize", lambda *args: [])
    with closing(cascade.pages(path)) as stream:
        first = next(stream)
        assert len(opened) == 1
        assert first["regions"][0]["attempts"][-1]["status"] == "skipped"
        assert "stub" in first["regions"][0]["attempts"][-1]["message"]
        assert first["routing"]["status"] == "completed"
        assert opened[0].raw is None
        second = next(stream)
        assert len(opened) == 2
        assert second["page"] == 2
        assert opened[1].raw is None


def test_real_bilingual_scan(tmp_path, monkeypatch):
    fixture = os.environ.get("INDIC_OCR_BILINGUAL_FIXTURE")
    if not fixture:
        pytest.skip("Set INDIC_OCR_BILINGUAL_FIXTURE to the local bilingual scan")
    original_run = subprocess.run
    languages = []

    def run(*args, **kwargs):
        command = args[0]
        if "-l" in command:
            assert kwargs["env"]["OMP_THREAD_LIMIT"] == "1"
            languages.append(command[command.index("-l") + 1])
        return original_run(*args, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)
    # Embed the scan at 300 DPI so PDFium rendering retains its text scale.
    with Image.open(fixture) as image:
        size = tuple(length * 72 / 300 for length in image.size)
    source = tmp_path / "scan.pdf"
    make_pdf(source, size=size, scan=fixture, image_size=size, image_origin=(0, 0))
    out = tmp_path / "out"
    assert main(["run", str(source), "--out", str(out)]) == 0
    page = json.loads((out / "page-0001.json").read_text(encoding="utf-8"))
    assert "भारत" in page["text"]
    assert "scanned test" in page["text"]
    assert languages == ["hin+eng", "eng"]
    assert page["routing"] == {
        "route": "ocr", "reason": "no_native_text", "status": "completed", "error": None,
    }


def test_pdf_page_evidence_exposes_raster_without_native_text(tmp_path):
    from indic_ocr import pdf

    path, scan = tmp_path / "geometry.pdf", tmp_path / "scan.png"
    Image.new("L", (80, 60), "white").save(scan)
    make_pdf(path, size=(180, 144), rotation=90, scan=scan)
    assert hasattr(pdf, "PDFPage"), "Missing PDF page inspection evidence"
    with pdfium.PdfDocument(path) as document, closing(document[0]) as page:
        evidence = pdf.PDFPage.inspect(page, 1)
    assert evidence.index == 1
    assert evidence.display_dimensions == (144, 180)
    assert evidence.native_text == ""
    assert evidence.region_bounds == ((50, 50, 425, 542),)
    assert evidence.inspection_error is None


@pytest.mark.parametrize("text", ["bad\ufffdmap", "\ue001", "fgUnh;", "\u093f"])
def test_native_usability_rejects_broken_text(text):
    assert classify(text)[0] == "suspicious"


def test_uninspectable_and_unrenderable_pdf_page_is_fatal(tmp_path, monkeypatch, capsys):
    path = tmp_path / "unreadable.pdf"
    make_pdf(path)

    def fail_inspection(self):
        raise pdfium.PdfiumError("cannot inspect")

    def fail_render(self, **kwargs):
        raise pdfium.PdfiumError("cannot render")

    monkeypatch.setattr(pdfium.PdfPage, "get_textpage", fail_inspection)
    monkeypatch.setattr(pdfium.PdfPage, "render", fail_render)
    monkeypatch.setattr(Tesseract, "prepare", lambda self: None)
    out = tmp_path / "out"
    assert main(["run", str(path), "--out", str(out)]) == 1
    stderr = capsys.readouterr().err
    assert "page 1:" in stderr and "cannot inspect" in stderr and "cannot render" in stderr
    assert not (out / "page-0001.json").exists()


def test_repeated_render_failure_keeps_native_text_and_reports_each_page(tmp_path, monkeypatch, capsys):
    path, scan = tmp_path / "mixed.pdf", tmp_path / "scan.png"
    Image.new("L", (80, 60), "white").save(scan)
    make_pdf_pages(path, [{"header": "7", "scan": scan}] * 2 + [{"header": "English"}])

    def fail_render(self, **kwargs):
        raise pdfium.PdfiumError("cannot render")

    monkeypatch.setattr(pdfium.PdfPage, "render", fail_render)
    monkeypatch.setattr(Tesseract, "prepare", lambda self: None)
    out = tmp_path / "out"
    assert main(["run", str(path), "--out", str(out)]) == 2
    stderr = capsys.readouterr().err
    for number in (1, 2):
        page = json.loads((out / f"page-{number:04d}.json").read_text(encoding="utf-8"))
        assert page["text"] == "7"
        assert page["routing"]["status"] == "failed"
        assert f"page {number}: tesseract failed: PDF rendering failed: cannot render" in stderr
    assert (out / "page-0003.json").exists()


def test_model_first_reads_with_vlm_and_skips_tesseract(tmp_path, monkeypatch):
    source = tmp_path / "page.png"
    Image.new("L", (30, 40), "white").save(source)
    calls = []
    monkeypatch.setattr(Tesseract, "prepare", lambda self: None)
    monkeypatch.setattr(Tesseract, "recognize", lambda *args: calls.append("tesseract") or [Line("x")])

    class GoodVLM(VLMTier):
        def recognize(self, image, dpi, origin):
            calls.append("vlm")
            return [Line("हिन्दी")]

    result, = cascade.pages(source, vlm=GoodVLM(), model_first=True)
    assert calls == ["vlm"]
    assert result["text"] == "हिन्दी"
    assert result["lines"][0]["engine"] == "vlm"


def test_model_first_falls_back_to_tesseract_when_vlm_unavailable(tmp_path, monkeypatch):
    source = tmp_path / "page.png"
    Image.new("L", (30, 40), "white").save(source)
    monkeypatch.setattr(Tesseract, "prepare", lambda self: None)
    monkeypatch.setattr(Tesseract, "recognize", lambda *args: [Line("हिन्दी")])

    class Missing(VLMTier):
        def prepare(self):
            raise TierUnavailable("no GPU")

        def recognize(self, image, dpi, origin):
            raise AssertionError("not reached")

    result, = cascade.pages(source, vlm=Missing(), model_first=True)
    assert result["text"] == "हिन्दी"
    attempts = result["regions"][0]["attempts"]
    assert attempts[0]["engine"] == "vlm" and attempts[0]["status"] == "skipped"
    assert attempts[1]["engine"] == "tesseract"


def test_paddle_vlm_is_unavailable_without_torch():
    from indic_ocr.vlm_paddle import PaddleOCRVL
    import importlib.util
    if importlib.util.find_spec("torch") is not None:
        pytest.skip("torch is installed")
    with pytest.raises(TierUnavailable):
        PaddleOCRVL().prepare()


def test_tesseract_rejects_unknown_language_set():
    import pytest
    with pytest.raises(ValueError):
        Tesseract("fra")


def test_mean_confidence_is_length_weighted():
    from indic_ocr.engines import Line, mean_confidence
    lines = [Line("aaaa", None, 100.0), Line("bb", None, 40.0), Line("c", None, None)]
    assert abs(mean_confidence(lines) - (4 * 100 + 2 * 40) / 6) < 1e-9
    assert mean_confidence([Line("x")]) is None
