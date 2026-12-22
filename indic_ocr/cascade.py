"""One page and one OCR engine invocation at a time."""

from contextlib import ExitStack, closing, contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Optional

from PIL import Image, ImageOps
import pypdfium2 as pdfium

from .engines import Line, StubVLM, Tesseract, TierUnavailable, mean_confidence
from .preprocess import clean_scan
from .pdf import DPI, MAX_PIXELS, PDFPage, Region
from .quality import area, check, intersection, native_coverage
from .crosscheck import check_page as crosscheck_page


@dataclass(frozen=True)
class PageRoutingRecord:
    page: int
    route: str
    reason: str
    status: str = "completed"
    error: Optional[str] = None


def _region_result(region, ocr, vlm, image, dpi, model_first=False, preprocess=True):
    attempts = []
    selected = None
    expected_ratio = None
    recognizers = {}

    def record(engine, tier, lines):
        nonlocal selected
        gate = check("\n".join(line.text for line in lines), expected_ratio)
        floor = getattr(recognizers.get(engine), "min_confidence", None)
        observed = mean_confidence(lines) if floor is not None else None
        if observed is not None:
            # Opt-in check: Tesseract word confidence also catches English errors, which the
            # Devanagari structure checks cannot see.
            gate["checks"]["confidence"] = {"passed": observed >= floor, "observed": observed, "minimum": floor}
            gate["passed"] = gate["passed"] and observed >= floor
        attempt = {"engine": engine, "tier": tier, "gate": gate, "status": "completed"}
        attempts.append(attempt)
        if lines and (selected is None or gate["passed"]):
            selected = (lines, attempt)
        return gate["passed"]

    if region.lines:
        passed = record("pdfium", 0, region.lines)
        if region.status == "usable":
            if passed:
                return selected, attempts
            expected_ratio = attempts[0]["gate"]["checks"]["script_ratio"]["observed"]

    recognizers = {"tesseract": ocr, "vlm": vlm}
    engines = [("tesseract", 1, ocr), ("vlm", 2, vlm)]
    if model_first and not isinstance(vlm, StubVLM):
        engines.reverse()  # a real model reads first, Tesseract is the fallback
    for engine, tier, recognizer in engines:
        try:
            recognizer.prepare()
            raster = image()
            if region.box == (0, 0, *raster.size):
                if preprocess:
                    # Whole-page reads only: line boxes then refer to the straightened page.
                    raster = clean_scan(raster)
                lines = recognizer.recognize(raster, dpi, region.box[:2])
            else:
                with raster.crop(region.box) as crop:
                    lines = recognizer.recognize(crop, dpi, region.box[:2])
            if record(engine, tier, lines):
                break
        except Exception as exc:
            status = "skipped" if isinstance(exc, (TierUnavailable, NotImplementedError)) else "failed"
            attempts.append({"engine": engine, "tier": tier, "gate": None, "status": status,
                             "message": str(exc) or type(exc).__name__})
    return selected, attempts


def _process(number, frame, regions, load_image, dpi, dpi_source, ocr, vlm,
             routing=None, inspection_error=None, model_first=False, preprocess=True,
             crosscheck=None):
    raster = None
    raster_error = None

    def image():
        nonlocal raster, raster_error
        if raster_error is not None:
            raise raster_error
        if raster is None:
            try:
                if area(frame) > MAX_PIXELS:
                    raise ValueError(f"OCR raster exceeds {MAX_PIXELS:,} pixels")
                raster = resources.enter_context(load_image())
            except Exception as exc:
                raster_error = exc
                raise
        return raster

    outputs = []
    provenance = []
    with ExitStack() as resources:
        if inspection_error is not None:
            try:
                image()
            except Exception as exc:
                raise ValueError(f"native inspection failed: {inspection_error}; {exc}") from exc
        for region in regions:
            selected, attempts = _region_result(region, ocr, vlm, image, max(1, round(dpi)), model_first, preprocess)
            if routing and routing.route == "ocr" and region.status != "usable":
                issue = _ocr_issue(attempts)
                if issue and routing.status != "failed":
                    status, message = issue
                    routing = replace(routing, status=status, error=message)
            lines, chosen = selected if selected else ([], None)
            outputs.extend((line, region, chosen) for line in lines)
            provenance.append({
                "box": region.box, "kind": region.kind, "triage": region.status,
                "triage_reason": region.reason, "attempts": attempts, "selected": chosen,
            })
        # The second engine reads the page again, so it needs the raster before this block
        # releases it. A rendered PDF page is closed on exit, which is why the copy happens here.
        crosscheck_raster = None
        if crosscheck is not None:
            try:
                crosscheck_raster = image()
                if preprocess:
                    # Line boxes refer to the straightened page, so crop from the same cleaned raster.
                    crosscheck_raster = clean_scan(crosscheck_raster)
                crosscheck_raster = crosscheck_raster.copy()
            except Exception:
                crosscheck_raster = None

    native_boxes = [line.box for line, region, chosen in outputs
                    if chosen["tier"] == 0 and region.status == "usable" and chosen["gate"]["passed"]]
    lines = []
    for line, region, chosen in outputs:
        if chosen["tier"] > 0 and line.box and any(
            2 * area(intersection(line.box, native)) > area(line.box) for native in native_boxes
        ):
            continue
        entry = {**asdict(line), "engine": chosen["engine"], "tier": chosen["tier"]}
        if line.conf is None:
            del entry["conf"]
        lines.append((line.box or region.box, entry))
    # No global sort: regions arrive in reading order and each engine returns its own
    # reading order, so sorting by y then x would interleave the columns of a page.
    result = [line for _, line in lines]
    page = {"page": number, "width": frame[2], "height": frame[3], "dpi": dpi,
            "dpi_source": dpi_source, "box_units": "pixels", "box_origin": "top-left",
            "lines": result, "text": "\n".join(line["text"] for line in result),
            "regions": provenance}
    warnings = _warnings(result, provenance)
    if crosscheck_raster is not None:
        boxes = [Line(entry["text"], tuple(entry["box"]) if entry.get("box") else None) for entry in result]
        verdict = crosscheck_page(crosscheck_raster, boxes, crosscheck)
        page["crosscheck"] = {"agreement": verdict.agreement, "flagged": verdict.flagged}
        if verdict.flagged:
            warnings.append(f"a second engine disagrees with this page (agreement {verdict.agreement:.2f})")
    if routing and routing.status == "failed":
        warnings.append(f"OCR step failed: {routing.error}")
    if warnings:
        page["warnings"] = warnings
    if routing:
        record = asdict(routing)
        page["page"] = record.pop("page")
        page["routing"] = record
    return page


def _warnings(lines, provenance):
    """Reasons a reader should not trust this page's text without looking at it."""
    found = []
    if not lines:
        found.append("no text found on this page")
    for region in provenance:
        chosen = region["selected"]
        if chosen and chosen["gate"] and not chosen["gate"]["passed"]:
            failed = [name for name, check in chosen["gate"]["checks"].items() if check["passed"] is False]
            found.append(f"quality gate failed ({', '.join(failed) or 'unknown check'}) in region {list(region['box'])}")
    return found


def _ocr_issue(attempts):
    ocr_attempts = [attempt for attempt in attempts if attempt["tier"] > 0]
    if any(attempt["gate"] and attempt["gate"]["passed"] for attempt in ocr_attempts):
        return None
    failed = [attempt for attempt in ocr_attempts if attempt["status"] == "failed"]
    if not failed and (not ocr_attempts or any(
        attempt["status"] == "completed" for attempt in ocr_attempts
    )):
        return None
    status = "failed" if failed else "skipped"
    message = "; ".join(f"{attempt['engine']} {attempt['status']}: {attempt['message']}"
                        for attempt in (failed or ocr_attempts))
    return status, message


def _pdf_route(page):
    usable = tuple(region for region in page.regions if region.status == "usable")
    reason, scans = native_coverage(page, usable)
    if reason == "usable_native":
        return PageRoutingRecord(page.index, "native", reason), usable

    # A single isolated scan can be cropped. With missing or garbled text,
    # retain the full page context and preserve any usable native lines.
    suspicious = tuple(region for region in page.regions if region.status == "suspicious")
    if len(scans) == 1 and not suspicious:
        ocr_region = scans[0]
    elif suspicious:
        ocr_region = Region(
            page.frame, "suspicious",
            tuple(line for region in suspicious for line in region.lines),
            "; ".join(dict.fromkeys(region.reason for region in suspicious)),
        )
    else:
        ocr_region = Region(page.frame)
    return PageRoutingRecord(page.index, "ocr", reason), (*usable, ocr_region)


@contextmanager
def _render_pdf(page, scale):
    with ExitStack() as resources:
        try:
            with closing(page.render(scale=scale, grayscale=True, limit_image_cache=True)) as bitmap:
                with closing(bitmap.to_pil()) as view:
                    # Grayscale PIL images can share the PDFium bitmap buffer.
                    raster = resources.enter_context(closing(view.copy()))
            del bitmap
        except Exception as exc:
            raise RuntimeError(f"PDF rendering failed: {exc}") from exc
        yield raster


def pages(path: Path, *, vlm=None, model_first=False, lang: str = "hin+eng",
          min_confidence: Optional[float] = None, autocontrast: bool = False,
          preprocess: bool = True, crosscheck=None):
    ocr = Tesseract(lang, min_confidence, autocontrast)
    vlm = StubVLM() if vlm is None else vlm
    if path.suffix.lower() == ".pdf":
        with pdfium.PdfDocument(path) as document:
            for index in range(len(document)):
                number = index + 1
                try:
                    page = document[index]
                    with closing(page):
                        evidence = PDFPage.inspect(page, number)
                        routing, regions = _pdf_route(evidence)
                        result = _process(number, evidence.frame, regions,
                                          lambda: _render_pdf(page, evidence.scale),
                                          evidence.dpi, "rendered", ocr, vlm, routing,
                                          evidence.inspection_error, model_first, preprocess, crosscheck)
                except (pdfium.PdfiumError, ValueError, OverflowError) as exc:
                    raise ValueError(f"{path}: page {number}: {exc}") from exc
                yield result

        return

    with Image.open(path) as source:
        for index in range(source.n_frames if hasattr(source, "n_frames") else 1):
            source.seek(index)
            orientation = source.getexif().get(274, 1)
            width, height = (source.height, source.width) if orientation in (5, 6, 7, 8) else source.size
            frame = (0, 0, width, height)
            resolution = source.info.get("dpi")
            has_dpi = bool(resolution and resolution[0] > 0 and abs(resolution[0] - resolution[1]) < 1)
            dpi = max(1, round(resolution[0])) if has_dpi else DPI

            def load():
                with ImageOps.exif_transpose(source) as oriented:
                    with oriented.convert("RGBA") as rgba, Image.new("RGB", rgba.size, "white") as white:
                        white.paste(rgba, mask=rgba.getchannel("A"))
                        return white.convert("L")

            yield _process(index + 1, frame, [Region(frame)], load, dpi,
                           "image metadata" if has_dpi else "assumed", ocr, vlm,
                           model_first=model_first, preprocess=preprocess, crosscheck=crosscheck)
