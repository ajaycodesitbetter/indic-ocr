"""Score real scans against reference text, with and without the cleanup.

The held-out sets in the README need a GPU or a dataset that is not in the repository.
This script takes any folder of scans plus one reference `.txt` per page, so a user can
measure the pipeline on their own pages:

    python scripts/score_scans.py --images scans/ --ground-truth text/
    python scripts/score_scans.py --images scans/ --ground-truth text/ --no-preprocess

Reference files are matched by stem (`p01.jpg` with `p01.txt`). CER and WER are
micro-averaged over all pages, the same way `indic_ocr.eval` scores the Hindi set.
"""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sys
import time

from indic_ocr.cascade import pages
from indic_ocr.eval import distance, normalize

IMAGE_SUFFIXES = {".bmp", ".gif", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}


def score(image: Path, reference: str, lang: str, preprocess: bool) -> tuple[str, int, int, int, int]:
    with closing(pages(image, lang=lang, preprocess=preprocess)) as stream:
        hypothesis = "\n".join(page["text"] for page in stream)
    reference_text, hypothesis_text = normalize(reference), normalize(hypothesis)
    characters = distance(reference_text, hypothesis_text)
    words = distance(reference_text.split(), hypothesis_text.split())
    return (image.stem, len(reference_text), characters,
            len(reference_text.split()), words)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--images", type=Path, required=True, help="folder of scans")
    parser.add_argument("--ground-truth", type=Path, required=True,
                        help="folder of reference text, one .txt per page")
    parser.add_argument("--lang", default="auto", help="Tesseract language set")
    parser.add_argument("--no-preprocess", action="store_true",
                        help="skip the automatic deskew and lighting cleanup")
    parser.add_argument("--json", action="store_true", help="print one JSON object")
    args = parser.parse_args(argv)

    images = sorted(path for path in args.images.iterdir()
                    if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES)
    if not images:
        print(f"no images in {args.images}", file=sys.stderr)
        return 1
    missing = [path.stem for path in images
               if not (args.ground_truth / f"{path.stem}.txt").is_file()]
    if missing:
        print(f"no reference text for: {', '.join(missing)}", file=sys.stderr)
        return 1

    started = time.monotonic()
    rows = [score(path, (args.ground_truth / f"{path.stem}.txt").read_text(encoding="utf-8"),
                  args.lang, not args.no_preprocess)
            for path in images]
    seconds = round(time.monotonic() - started, 1)

    total_chars = sum(row[1] for row in rows)
    total_edits = sum(row[2] for row in rows)
    total_words = sum(row[3] for row in rows)
    total_word_edits = sum(row[4] for row in rows)
    result = {
        "pages": len(rows),
        "characters": total_chars,
        "words": total_words,
        "cer": round(total_edits / max(1, total_chars), 3),
        "wer": round(total_word_edits / max(1, total_words), 3),
        "preprocess": not args.no_preprocess,
        "lang": args.lang,
        "seconds": seconds,
        "per_page": [{"page": row[0], "characters": row[1],
                      "cer": round(row[2] / max(1, row[1]), 3),
                      "wer": round(row[4] / max(1, row[3]), 3)} for row in rows],
    }
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0

    for page in result["per_page"]:
        print(f"{page['page']:>6}  chars {page['characters']:>6}  CER {page['cer']:.3f}  WER {page['wer']:.3f}")
    print(f"\n{result['pages']} pages, {total_chars} characters, "
          f"CER {result['cer']:.3f}, WER {result['wer']:.3f} "
          f"(preprocess {'on' if result['preprocess'] else 'off'}, lang {args.lang}, {seconds}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
