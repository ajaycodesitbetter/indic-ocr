"""Build a Hindi evaluation set from validated Wikisource pages.

The Hindi scoreboard in the README was measured on pages that are not in the repository, so
nobody else can check those numbers. This script rebuilds an equivalent set from the public
source: proofread level 4 pages on hi.wikisource.org, their scan image and their transcribed
text, plus a manifest that keeps the attribution each licence asks for.

    python scripts/build_hindi_eval.py --shortlist shortlist.json --out hindi-eval
    python scripts/score_scans.py --images hindi-eval/images --ground-truth hindi-eval/ground_truth

The shortlist is the JSON this repository's notes use: a list of works, each with a
`book_file` (the Commons file name), a `file_page`, a `scan_license`, and `validated_pages`
holding `page` (the hi.wikisource URL) and `chars`. Scans are public domain; the transcribed
text is CC BY-SA 4.0 and the manifest points back at every page it came from.

Two things this script cannot judge for you: whether a scan's Commons page really carries the
licence the shortlist claims, and whether the transcription matches the scan. A page whose
transcription leaves out decorative matter the scan shows (a verse header, a table) scores
badly for a reason that is not the OCR's fault, so read the per-page numbers before trusting
the average.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import urllib.parse
import urllib.request
from typing import Optional

USER_AGENT = "indic-ocr-eval-builder/0.1 (https://github.com/ajaycodesitbetter/indic-ocr)"
ALLOWED_WIDTHS = (320, 640, 800, 1024, 1280, 1920)  # Wikimedia rejects other thumbnail widths


def _get(url: str, timeout: int = 60) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def api(host: str, params: dict) -> dict:
    query = urllib.parse.urlencode({**params, "format": "json", "formatversion": "2"})
    return json.loads(_get(f"https://{host}/w/api.php?{query}"))


def scan_url(book_file: str, page_number: int, width: int) -> str:
    """The rendered scan of one page of a DjVu or PDF file on Commons."""
    name = book_file.replace(" ", "_")
    digest = hashlib.md5(name.encode("utf-8")).hexdigest()
    quoted = urllib.parse.quote(name)
    return (f"https://upload.wikimedia.org/wikipedia/commons/thumb/{digest[0]}/{digest[:2]}/{quoted}"
            f"/page{page_number}-{width}px-{quoted}.jpg")


def clean(wikitext: str) -> str:
    """Strip the transcription's markup down to the words a reader sees."""
    text = re.sub(r"<noinclude>.*?</noinclude>", " ", wikitext, flags=re.S)
    text = re.sub(r"<includeonly>.*?</includeonly>", " ", text, flags=re.S)
    text = re.sub(r"<ref[^>]*>.*?</ref>", " ", text, flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    for _ in range(3):  # nested templates, innermost first
        text = re.sub(r"\{\{[^{}]*\}\}", " ", text)
    text = re.sub(r"\[\[[^\]|]*\|([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"\[\[([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"\[https?://[^\s\]]+\s*([^\]]*)\]", r"\1", text)
    text = re.sub(r"'{2,}", "", text)
    lines = [line.strip() for line in text.splitlines()]
    lines = [line for line in lines if line and not line.startswith(("|", "!", "{{", "}}"))]
    return "\n".join(lines)


def page_number_of(title: str) -> Optional[int]:
    tail = title.rsplit("/", 1)[-1]
    digits = re.sub(r"[^\d]", "", tail)
    return int(digits) if digits else None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--shortlist", type=Path, required=True,
                        help="JSON list of works with their validated pages")
    parser.add_argument("--out", type=Path, required=True, help="output folder")
    parser.add_argument("--width", type=int, default=1280, choices=ALLOWED_WIDTHS,
                        help="scan thumbnail width in pixels")
    parser.add_argument("--min-chars", type=int, default=200,
                        help="skip a page whose transcription is shorter than this")
    args = parser.parse_args(argv)

    (args.out / "images").mkdir(parents=True, exist_ok=True)
    (args.out / "ground_truth").mkdir(parents=True, exist_ok=True)
    works = json.loads(args.shortlist.read_text(encoding="utf-8"))

    manifest, skipped = [], []
    for work in works:
        book = work["book_file"]
        for entry in work.get("validated_pages", []):
            title = urllib.parse.unquote(entry["page"].split("/wiki/", 1)[1])
            number = page_number_of(title)
            if number is None:
                skipped.append((title, "no page number in the title"))
                continue
            wikitext = api("hi.wikisource.org",
                           {"action": "parse", "page": title, "prop": "wikitext"})["parse"]["wikitext"]
            body = clean(wikitext)
            if len(body) < args.min_chars:
                skipped.append((title, f"transcription is {len(body)} characters"))
                continue
            stem = re.sub(r"[^0-9A-Za-z\u0900-\u097F._-]", "_",
                          f"{Path(book).stem[:14]}-{title.rsplit('/', 1)[-1]}")
            image = _get(scan_url(book, number, args.width))
            (args.out / "images" / f"{stem}.jpg").write_bytes(image)
            (args.out / "ground_truth" / f"{stem}.txt").write_text(body + "\n", encoding="utf-8")
            manifest.append({
                "id": stem, "book": book, "page_number": number,
                "wikisource_page": entry["page"], "image_width": args.width,
                "characters": len(body), "scan_license": work.get("scan_license"),
                "file_page": work.get("file_page"),
                "text_license": "CC BY-SA 4.0, Wikisource contributors",
            })
            print(f"{stem}: {len(body)} characters, {len(image)} bytes of scan")

    (args.out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n",
                                            encoding="utf-8")
    for title, reason in skipped:
        print(f"skipped {title}: {reason}", file=sys.stderr)
    print(f"{len(manifest)} pages written to {args.out}, {len(skipped)} skipped")
    return 0 if manifest else 1


if __name__ == "__main__":
    raise SystemExit(main())
