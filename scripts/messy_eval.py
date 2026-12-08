"""Synthetic messy-scan check: CER on clean, skewed and unevenly lit pages.

Pages are rendered from built-in English text, so the check needs no downloads.
Usage: python scripts/messy_eval.py [--lang eng] [--skew 8] [--keep DIR]
"""

import argparse
import json
from pathlib import Path
import random
import tempfile

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from indic_ocr.cascade import pages
from indic_ocr.eval import distance, normalize

TEXT = (
    "The committee met on Tuesday to review the annual report. Members noted that revenue grew by "
    "twelve percent while operating costs stayed flat. A short discussion followed about hiring, "
    "training budgets and the planned move to a new office near the river. The chair asked for a "
    "written summary of each proposal before the next meeting. "
    "Several readers asked whether the archive could be searched by date, author or subject. The "
    "librarian explained that scanned pages must first be converted into text, and that old prints "
    "with faded ink or crooked margins are the hardest to read. Careful preparation of each image "
    "improves the result more than choosing a larger model. "
    "In the afternoon the group walked through the garden, counted forty seven varieties of roses, "
    "and agreed to publish the catalogue before the spring festival. Volunteers will photograph every "
    "plant, record its location and write a short description in plain language."
)
FONT = "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf"


def render(seed: int, size=(1654, 2339), font_size=34) -> tuple[Image.Image, str]:
    rng = random.Random(seed)
    words = TEXT.split()
    rng.shuffle(words)
    font = ImageFont.truetype(FONT, font_size)
    page = Image.new("L", size, 255)
    draw = ImageDraw.Draw(page)
    x0, y, max_w = 150, 180, size[0] - 300
    lines, line = [], ""
    for word in words * 12:
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) > max_w:
            lines.append(line)
            line = word
        else:
            line = trial
        if len(lines) == 38:
            break
    for text in lines:
        draw.text((x0, y), text, font=font, fill=20)
        y += int(font_size * 1.5)
    return page, "\n".join(lines)


def skew(page: Image.Image, degrees: float) -> Image.Image:
    return page.rotate(degrees, resample=Image.BICUBIC, fillcolor=255)


def shade(page: Image.Image, seed: int) -> Image.Image:
    """Dark gradient across the page plus a corner shadow, like a phone photo."""
    w, h = page.size
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    light = 0.95 - 0.55 * (xx / w) - 0.15 * (yy / h)
    light -= 0.25 * np.exp(-(((xx - w) ** 2 + yy ** 2) / (0.35 * w) ** 2))
    out = np.asarray(page, dtype=np.float32) * np.clip(light, 0.2, 1)
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))


def cer(reference: str, hypothesis: str) -> float:
    ref, hyp = normalize(reference), normalize(hypothesis)
    return distance(ref, hyp) / max(1, len(ref))


def run(args) -> dict:
    root = Path(args.keep) if args.keep else Path(tempfile.mkdtemp(prefix="messy-"))
    root.mkdir(parents=True, exist_ok=True)
    variants = {
        "clean": lambda p, s: p,
        f"skew{args.skew:g}": lambda p, s: skew(p, args.skew),
        "shading": lambda p, s: shade(p, s),
        f"skew{args.skew:g}+shading": lambda p, s: shade(skew(p, args.skew), s),
    }
    results = {name: [] for name in variants}
    flagged = {name: 0 for name in variants}
    for seed in range(args.pages):
        clean, truth = render(seed)
        for name, make in variants.items():
            path = root / f"p{seed}-{name}.png"
            make(clean, seed).save(path, dpi=(200, 200))
            page = next(iter(pages(path, lang=args.lang)))
            results[name].append(cer(truth, page["text"]))
            flagged[name] += bool(page.get("warnings"))
    return {name: {"mean_cer": round(sum(v) / len(v), 4), "pages": len(v), "flagged_pages": flagged[name]}
            for name, v in results.items()}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", default="eng")
    ap.add_argument("--skew", type=float, default=8.0)
    ap.add_argument("--pages", type=int, default=4)
    ap.add_argument("--keep")
    ap.add_argument("--max-cer", type=float, default=None, help="exit 1 if any variant is worse than this")
    args = ap.parse_args()
    report = run(args)
    print(json.dumps(report, indent=2))
    if args.max_cer is not None and any(v["mean_cer"] > args.max_cer for v in report.values()):
        raise SystemExit(1)
