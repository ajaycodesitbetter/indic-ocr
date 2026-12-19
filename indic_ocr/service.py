"""HTTP service: send one document, get the page text back as JSON or Markdown."""

from contextlib import closing
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from pypdfium2 import PdfiumError

from .cascade import pages as read_pages
from .engines import Tesseract

VERSION = "0.1.0"
IMAGE_SUFFIXES = {".bmp", ".gif", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}
ALLOWED_SUFFIXES = IMAGE_SUFFIXES | {".pdf"}
LANGUAGES = {"auto", "hin+eng", "eng", "hin"}
OUTPUTS = {"json", "markdown"}
CHUNK = 1 << 20
DEFAULT_MAX_UPLOAD = 25 * 1024 * 1024
DEFAULT_MAX_PAGES = 20

FORM_PAGE = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<title>indic-ocr</title>
<style>
  body {{ font: 16px/1.5 system-ui, sans-serif; max-width: 40rem; margin: 3rem auto; padding: 0 1rem; }}
  label {{ display: block; margin: .75rem 0 .25rem; }}
  button {{ margin-top: 1.25rem; padding: .5rem 1rem; }}
</style>
<h1>indic-ocr</h1>
<p>Hindi and English OCR for PDFs and images. The response is page JSON; ask for
<code>output=markdown</code> to get a document instead.</p>
<form action="/ocr" method="post" enctype="multipart/form-data">
  <label>Document (PDF or image) <input type="file" name="file" required></label>
  <label>Language
    <select name="lang">
      <option value="auto" selected>auto (per page)</option>
      <option value="hin+eng">hin+eng</option>
      <option value="hin">hin</option>
      <option value="eng">eng</option>
    </select>
  </label>
  <label>Output
    <select name="output">
      <option value="json" selected>json</option>
      <option value="markdown">markdown</option>
    </select>
  </label>
  <label><input type="checkbox" name="autocontrast" value="true"> stretch contrast before reading</label>
  <label><input type="checkbox" name="preprocess" value="true" checked> deskew and clean whole-page scans</label>
  <button type="submit">Read it</button>
</form>
<p>Page limit: {max_pages}. Upload limit: {max_upload_mb} MB.</p>
"""


def _tesseract_status() -> dict:
    """What the health check can say about the engine without running a page."""
    ocr = Tesseract("hin+eng")
    if not ocr.binary:
        return {"installed": False, "version": None, "languages": []}
    try:
        version = subprocess.run([ocr.binary, "--version"], capture_output=True, text=True,
                                 timeout=30).stdout.splitlines()[0].strip()
        listed = ocr._run("--list-langs").splitlines()[1:]
        languages = sorted(name.strip() for name in listed if name.strip())
    except (RuntimeError, OSError, subprocess.TimeoutExpired, IndexError):
        return {"installed": True, "version": None, "languages": []}
    return {"installed": True, "version": version, "languages": languages}


def _page_payload(page: dict) -> dict:
    """The fields a caller needs, without the per-region provenance trail."""
    return {
        "page": page["page"],
        "text": page["text"],
        "warnings": page.get("warnings", []),
        "engines": sorted({line["engine"] for line in page["lines"]}),
        "routing": page.get("routing"),
    }


def _markdown(filename: str, results: list) -> str:
    parts = [f"# {filename}"]
    for page in results:
        parts.append(f"## Page {page['page']}")
        if page.get("warnings"):
            parts.append(f"> **WARNING (indic-ocr): {'; '.join(page['warnings'])}. Check this page by hand.**")
        parts.append(page["text"])
    return "\n\n".join(parts) + "\n"


def create_app(*, max_upload_bytes: int = DEFAULT_MAX_UPLOAD,
               max_pages: int = DEFAULT_MAX_PAGES) -> FastAPI:
    """Build the app. Limits are arguments so a deployment can tighten them."""
    if max_upload_bytes <= 0 or max_pages <= 0:
        raise ValueError("limits must be positive")
    app = FastAPI(
        title="indic-ocr",
        version=VERSION,
        summary="Hindi and English OCR for PDFs and images.",
    )

    @app.get("/", response_class=HTMLResponse)
    def form() -> str:
        return FORM_PAGE.format(max_pages=max_pages,
                                max_upload_mb=round(max_upload_bytes / (1024 * 1024), 1))

    @app.get("/health")
    def health() -> JSONResponse:
        tesseract = _tesseract_status()
        ready = tesseract["installed"] and {"eng"} <= set(tesseract["languages"])
        return JSONResponse({
            "status": "ok" if ready else "degraded",
            "version": VERSION,
            "tesseract": tesseract,
            "limits": {"max_upload_bytes": max_upload_bytes, "max_pages": max_pages},
        }, status_code=200 if ready else 503)

    @app.post("/ocr")
    async def ocr(file: UploadFile = File(...),
                  lang: str = Form("auto"),
                  min_confidence: Optional[float] = Form(None),
                  autocontrast: bool = Form(False),
                  preprocess: bool = Form(True),
                  page_limit: int = Form(0),
                  output: str = Form("json")):
        if lang not in LANGUAGES:
            raise HTTPException(422, f"lang must be one of {sorted(LANGUAGES)}")
        if output not in OUTPUTS:
            raise HTTPException(422, f"output must be one of {sorted(OUTPUTS)}")
        if min_confidence is not None and not 0 <= min_confidence <= 100:
            raise HTTPException(422, "min_confidence is a Tesseract word confidence, 0 to 100")
        if page_limit < 0:
            raise HTTPException(422, "page_limit cannot be negative")
        limit = page_limit or max_pages
        if limit > max_pages:
            raise HTTPException(422, f"page_limit is capped at {max_pages} on this server")
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in ALLOWED_SUFFIXES:
            raise HTTPException(400, f"unsupported file type {suffix or '(none)'}; "
                                     f"send a PDF or one of {', '.join(sorted(IMAGE_SUFFIXES))}")

        with tempfile.TemporaryDirectory(prefix="indic-ocr-upload-") as tmp:
            target = Path(tmp) / f"input{suffix}"
            size = 0
            with target.open("wb") as handle:
                while chunk := await file.read(CHUNK):
                    size += len(chunk)
                    if size > max_upload_bytes:
                        raise HTTPException(413, f"upload is larger than {max_upload_bytes} bytes")
                    handle.write(chunk)
            if size == 0:
                raise HTTPException(400, "the upload is empty")

            started = time.monotonic()
            results = []
            truncated = False
            try:
                with closing(read_pages(target, lang=lang, min_confidence=min_confidence,
                                        autocontrast=autocontrast, preprocess=preprocess)) as stream:
                    for page in stream:
                        if len(results) >= limit:
                            truncated = True
                            break
                        results.append(page)
            except (PdfiumError, ValueError) as exc:
                raise HTTPException(422, f"cannot read {file.filename}: {exc}")
            except (OSError, RuntimeError) as exc:
                raise HTTPException(500, f"OCR failed: {exc}")
            elapsed = time.monotonic() - started

        if output == "markdown":
            return PlainTextResponse(_markdown(file.filename or "document", results),
                                     media_type="text/markdown")

        payloads = [_page_payload(page) for page in results]
        return JSONResponse({
            "filename": file.filename,
            "lang": lang,
            "page_count": len(payloads),
            "truncated": truncated,
            "needs_review": sum(1 for page in payloads if page["warnings"]),
            "seconds": round(elapsed, 2),
            "pages": payloads,
        })

    return app


app = create_app()
