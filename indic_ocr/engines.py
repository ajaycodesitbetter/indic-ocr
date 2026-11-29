"""OCR tier interfaces and Tesseract's page-relative pixel boxes."""

from abc import ABC, abstractmethod
import csv
from dataclasses import dataclass, field
import io
from statistics import mean
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Optional
import unicodedata as ud

from PIL import Image, ImageOps

Box = tuple[int, int, int, int]


@dataclass(frozen=True)
class Line:
    text: str
    box: Optional[Box] = None
    conf: Optional[float] = field(default=None, compare=False)


def _overlaps(a: Box, b: Box) -> bool:
    width = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    height = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    intersection = width * height
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - intersection
    return 2 * intersection > union


class TierUnavailable(RuntimeError):
    pass


class Tesseract:
    def __init__(self, lang: str = "hin+eng", min_confidence: Optional[float] = None,
                 autocontrast: bool = False):
        if lang not in {"hin+eng", "eng", "hin", "auto"}:
            raise ValueError(f"unsupported language set: {lang}")
        self.lang = lang
        self.min_confidence = min_confidence
        self.autocontrast = autocontrast
        self.binary = shutil.which("tesseract")
        self.checked = False

    def _run(self, *args: str) -> str:
        try:
            completed = subprocess.run(
                [self.binary, *args], capture_output=True, check=True,
                encoding="utf-8", errors="replace", timeout=90,
                env={**os.environ, "OMP_THREAD_LIMIT": "1"},
            )
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(exc.stderr.strip() or f"Tesseract exit {exc.returncode}") from exc
        return completed.stdout

    def prepare(self) -> None:
        if not self.binary:
            raise TierUnavailable("Tesseract executable is missing")
        if not self.checked:
            languages = set(self._run("--list-langs").splitlines())
            needed = {"hin", "eng"} if self.lang == "auto" else set(self.lang.split("+"))
            missing = sorted(needed - languages)
            if missing:
                raise TierUnavailable(f"Tesseract traineddata missing: {', '.join(missing)}")
            self.checked = True

    def _auto(self, path: Path, dpi: int, origin: tuple[int, int]) -> list[Line]:
        mixed = parse_tsv(self._run(str(path), "stdout", "-l", "hin+eng", "--dpi", str(dpi), "tsv"), origin)
        text = "".join(line.text for line in mixed)
        letters = [char for char in text if char.isalpha()]
        devanagari = sum(ud.name(char, "").startswith("DEVANAGARI") for char in letters)
        # With almost no Devanagari the page is English: the Hindi model only adds errors.
        if letters and devanagari / len(letters) >= 0.02:
            return mixed
        return parse_tsv(self._run(str(path), "stdout", "-l", "eng", "--dpi", str(dpi), "tsv"), origin)

    def recognize(self, image: Image.Image, dpi: int, origin: tuple[int, int]) -> list[Line]:
        self.prepare()
        with tempfile.TemporaryDirectory(prefix="indic-ocr-") as tmp:
            path = Path(tmp) / "region.png"
            # Optional: stretch a faded scan to full contrast (grayscale, 1% clipped each end).
            (ImageOps.autocontrast(image.convert("L"), cutoff=1) if self.autocontrast else image).save(path)
            if self.lang == "auto":
                return self._auto(path, dpi, origin)
            mixed = parse_tsv(self._run(str(path), "stdout", "-l", self.lang, "--dpi", str(dpi), "tsv"), origin)
            if self.lang != "hin+eng":
                return mixed
            try:
                english = parse_tsv(self._run(str(path), "stdout", "-l", "eng", "--dpi", str(dpi), "tsv"), origin)
            except (RuntimeError, OSError, subprocess.TimeoutExpired, ValueError):
                return mixed

        for index, line in enumerate(mixed):
            if any(ud.name(char, "").startswith("DEVANAGARI") for char in line.text):
                continue
            best = line
            for candidate in english:
                if (candidate.conf is not None
                        and (best.conf is None or candidate.conf > best.conf)
                        and _overlaps(line.box, candidate.box)):
                    best = candidate
            mixed[index] = best
        return mixed


def _score(lines: list[Line]) -> float:
    """Length-weighted mean confidence: a cheap way to compare two readings of one region."""
    total = sum(len(line.text) for line in lines if line.conf is not None)
    if not total:
        return 0.0
    return sum(len(line.text) * line.conf for line in lines if line.conf is not None) / total


def mean_confidence(lines: list[Line]) -> Optional[float]:
    """Length-weighted mean word confidence of a reading, or None when there are no scores."""
    scored = [line for line in lines if line.conf is not None]
    total = sum(len(line.text) for line in scored)
    if not total:
        return None
    return sum(len(line.text) * line.conf for line in scored) / total


def parse_tsv(tsv: str, origin: tuple[int, int] = (0, 0)) -> list[Line]:
    groups = {}
    rows = csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE)
    fields = {"level", "page_num", "block_num", "par_num", "line_num",
              "left", "top", "width", "height", "text"}
    if not fields.issubset(rows.fieldnames or ()):
        raise ValueError("invalid Tesseract TSV header")
    for row in rows:
        if row["level"] != "5" or not (word := (row["text"] or "").strip()):
            continue
        key = tuple(row[field] for field in ("page_num", "block_num", "par_num", "line_num"))
        x, y, width, height = (int(row[field]) for field in ("left", "top", "width", "height"))
        x, y = x + origin[0], y + origin[1]
        raw_conf = row.get("conf")
        conf = float(raw_conf) if raw_conf else None
        groups.setdefault(key, []).append(Line(word, (x, y, x + width, y + height), conf))
    lines = []
    for words in groups.values():
        scores = [word.conf for word in words if word.conf is not None and 0 <= word.conf <= 100]
        lines.append(Line(
            " ".join(word.text for word in words),
            (min(w.box[0] for w in words), min(w.box[1] for w in words),
             max(w.box[2] for w in words), max(w.box[3] for w in words)),
            mean(scores) if scores else None,
        ))
    return lines


class VLMTier(ABC):
    def prepare(self) -> None:
        """Load the model. Raise TierUnavailable when it cannot run on this host."""

    @abstractmethod
    def recognize(self, image: Image.Image, dpi: int, origin: tuple[int, int]) -> list[Line]:
        """Return reading-order lines with optional page-relative pixel boxes."""


class StubVLM(VLMTier):
    def prepare(self) -> None:
        raise NotImplementedError("VLM tier is a stub")

    def recognize(self, image: Image.Image, dpi: int, origin: tuple[int, int]) -> list[Line]:
        raise NotImplementedError("VLM tier is a stub")
