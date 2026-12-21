"""Local OCR and evaluation commands."""

import argparse
from contextlib import closing
from dataclasses import asdict
import json
from pathlib import Path
import sys

from pypdfium2 import PdfiumError

from .cascade import pages
from .dataset import load_dataset, prepare_dataset
from .eval import evaluate_dataset, evaluate_jsonl

IMAGE_SUFFIXES = {".bmp", ".gif", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}


def run_document(source: Path, output: Path, vlm=None, model_first: bool = False,
                 lang: str = "hin+eng", min_confidence=None,
                 autocontrast: bool = False, preprocess: bool = True, crosscheck=None) -> int:
    """Write document.md and page JSON; return how many pages carry a warning."""
    output.mkdir(parents=True, exist_ok=True)
    messages = set()
    flagged = 0
    with (output / "document.md").open("w", encoding="utf-8") as markdown, closing(pages(source, vlm=vlm, model_first=model_first, lang=lang,
                                             min_confidence=min_confidence, autocontrast=autocontrast,
                                             preprocess=preprocess, crosscheck=crosscheck)) as stream:
        for page in stream:
            number = page["page"]
            if number > 1:
                markdown.write("\n---\n\n")
            markdown.write(f"## Page {number}\n\n")
            if page.get("warnings"):
                flagged += 1
                markdown.write(f"> **WARNING (indic-ocr): {'; '.join(page['warnings'])}. Check this page by hand.**\n\n")
                print(f"{source}: page {number}: WARNING: {'; '.join(page['warnings'])}", file=sys.stderr)
            markdown.write(f"{page['text']}\n")
            (output / f"page-{number:04d}.json").write_text(
                json.dumps(page, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
            )
            routing = page.get("routing")
            if routing and routing["status"] == "failed":
                print(f"{source}: page {number}: {routing['error']}", file=sys.stderr)
            for region in page["regions"]:
                for attempt in region["attempts"]:
                    if message := attempt.get("message"):
                        key = attempt["engine"], attempt["status"], message
                        if routing and routing["status"] == "failed" and attempt["status"] == "failed":
                            continue  # The page-level error already identifies the failed step.
                        if key not in messages:
                            print(f"{source}: page {number}: {key[0]} {key[1]}: {message}",
                                  file=sys.stderr)
                            messages.add(key)
    return flagged


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="indic-ocr")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="extract text from a PDF, image, or image directory")
    run.add_argument("input", type=Path)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--vlm", choices=["none", "paddleocr-vl"], default="none",
                     help="Tier 2 model (paddleocr-vl needs a GPU and the vlm extra)")
    run.add_argument("--model-first", action="store_true",
                     help="read with the Tier 2 model first and use Tesseract as the fallback")
    store_cmd = commands.add_parser("store", help="import run output into a SQLite database")
    store_cmd.add_argument("db", type=Path)
    store_cmd.add_argument("source", type=Path, help="the original PDF or image")
    store_cmd.add_argument("output", type=Path, help="the indic-ocr run output directory")
    find = commands.add_parser("search", help="full-text search a database")
    find.add_argument("db", type=Path)
    find.add_argument("query")
    export = commands.add_parser("export", help="export the selected page results as JSONL")
    export.add_argument("db", type=Path)
    export.add_argument("out", type=Path)
    run.add_argument("--lang", choices=["hin+eng", "eng", "hin", "auto"], default="hin+eng",
                     help="Tesseract language set; eng is better on English-only documents")
    run.add_argument("--min-confidence", type=float, default=None, metavar="N",
                     help="fail the quality gate when mean Tesseract word confidence is below N (0-100) so the page escalates to the next tier")
    run.add_argument("--autocontrast", action="store_true",
                     help="stretch the contrast of each image before Tesseract reads it (helps faded Hindi scans)")
    run.add_argument("--no-preprocess", action="store_true",
                     help="skip the automatic deskew and lighting cleanup of whole-page scans")
    run.add_argument("--crosscheck-model", type=Path, default=None, metavar="DIR",
                     help="read each page again with the PaddleOCR Devanagari model in DIR (needs the crosscheck extra) and flag the pages the two engines disagree on")
    prepare = commands.add_parser("prepare-eval", help="prepare a local evaluation ZIP")
    prepare.add_argument("archive", type=Path)
    prepare.add_argument("--mapping", type=Path, required=True)
    prepare.add_argument("--out", type=Path, required=True)
    score = commands.add_parser("eval", help="score predictions against a dataset or a JSONL manifest")
    score.add_argument("manifest", type=Path)
    score.add_argument("--predictions", type=Path)
    serve = commands.add_parser("serve", help="run the HTTP service (needs the serve extra)")
    serve.add_argument("--host", default="127.0.0.1", help="bind address; use 0.0.0.0 inside a container")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--max-pages", type=int, default=20, help="most pages one request may read")
    serve.add_argument("--max-upload-mb", type=int, default=25, help="largest upload accepted")
    args = parser.parse_args(argv)

    if args.command == "serve":
        try:
            import uvicorn
        except ImportError:
            print("indic-ocr: the serve extra is not installed "
                  "(python -m pip install 'indic-ocr[serve]')", file=sys.stderr)
            return 1
        from .service import create_app
        if args.max_pages < 1 or args.max_upload_mb < 1:
            print("indic-ocr: --max-pages and --max-upload-mb must be positive", file=sys.stderr)
            return 1
        uvicorn.run(create_app(max_pages=args.max_pages,
                               max_upload_bytes=args.max_upload_mb * 1024 * 1024),
                    host=args.host, port=args.port)
        return 0

    vlm = None
    crosscheck = None
    flagged = 0
    if args.command == "run" and getattr(args, "crosscheck_model", None):
        from .crosscheck import CrosscheckUnavailable, DevanagariRecognizer
        try:
            crosscheck = DevanagariRecognizer(args.crosscheck_model)
        except CrosscheckUnavailable as exc:
            print(f"indic-ocr: {exc}", file=sys.stderr)
            return 1
    if args.command == "run" and args.vlm == "paddleocr-vl":
        from .vlm_paddle import PaddleOCRVL
        vlm = PaddleOCRVL()
    try:
        if args.command in {"store", "search", "export"}:
            from . import store
            db = store.connect(args.db)
            if args.command == "store":
                print(f"run {store.import_run(db, args.source, args.output)} imported")
            elif args.command == "search":
                for doc, page, run, snippet, name in store.search(db, args.query):
                    print(f"{name} p{page} (run {run}): {snippet}")
            else:
                store.export_jsonl(db, args.out)
            return 0
        if args.command == "prepare-eval":
            prepare_dataset(args.archive, args.mapping, args.out)
        elif args.command == "eval":
            if args.predictions is None:
                result = evaluate_jsonl(args.manifest)
            else:
                result = asdict(evaluate_dataset(load_dataset(args.manifest), args.predictions))
            print(json.dumps(result, indent=2))
        elif args.input.is_dir():
            images = sorted(path for path in args.input.iterdir()
                            if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES)
            if not images:
                raise ValueError("input directory has no supported images")
            flagged = sum(run_document(image, args.out / image.name, vlm, args.model_first, args.lang,
                                       args.min_confidence, args.autocontrast, not args.no_preprocess,
                                       crosscheck)
                          for image in images)
        else:
            flagged = run_document(args.input, args.out, vlm, args.model_first, args.lang, args.min_confidence,
                                   args.autocontrast, not args.no_preprocess, crosscheck)
        if flagged:
            print(f"indic-ocr: {flagged} page(s) need review (see WARNING lines and document.md)", file=sys.stderr)
            return 2
    except PdfiumError as exc:
        print(f"indic-ocr: {args.input}: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError, OverflowError) as exc:
        print(f"indic-ocr: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
