"""Corpus-level micro-averaged edit rates for transcribed pages."""

from dataclasses import dataclass
import json
from pathlib import Path
import stat
from typing import TYPE_CHECKING, Optional
import unicodedata as ud

from .quality import VIRAMA, consonant
if TYPE_CHECKING:
    from .dataset import EvaluationDataset

ZWJ = "\u200d"
ZWNJ = "\u200c"


def normalize(text: str) -> str:
    return " ".join(ud.normalize("NFC", text.replace(ZWJ, "")).split())


def aksharas(text: str) -> list[str]:
    """Tokenize normalized text using the rules in docs/scoring.md."""
    tokens = []
    index = 0
    while index < len(text):
        start = index
        char = text[index]
        index += 1
        if char != " " and not ud.category(char).startswith("M"):
            while index < len(text) and ud.category(text[index]).startswith("M"):
                mark = text[index]
                index += 1
                if mark != VIRAMA or not consonant(char):
                    continue
                if index < len(text) and text[index] == ZWNJ:
                    index += 1
                    break
                if index < len(text) and consonant(text[index]):
                    char = text[index]
                    index += 1
        tokens.append(text[start:index])
    return tokens


def distance(reference, hypothesis) -> int:
    # The row has the length of the shorter sequence.
    if len(hypothesis) > len(reference):
        reference, hypothesis = hypothesis, reference
    row = list(range(len(hypothesis) + 1))
    for index, token in enumerate(reference, 1):
        next_row = [index]
        for column, candidate in enumerate(hypothesis, 1):
            next_row.append(min(row[column] + 1, next_row[-1] + 1,
                                row[column - 1] + (token != candidate)))
        row = next_row
    return row[-1]


def evaluate(records) -> dict:
    totals = {metric: [0, 0] for metric in ("cer", "wer", "akshara_cer")}
    count, failures = 0, 0
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("reference"), str):
            raise ValueError(f"record {count + 1} requires a string reference")
        if "hypothesis" not in record or not isinstance(record["hypothesis"], (str, type(None))):
            raise ValueError(f"record {count + 1} requires a string or null hypothesis")
        hypothesis = record["hypothesis"]
        count += 1
        failures += hypothesis is None
        ref, hyp = normalize(record["reference"]), normalize(hypothesis or "")
        for metric, tokenize in (("cer", list), ("wer", str.split), ("akshara_cer", aksharas)):
            reference, candidate = tokenize(ref), tokenize(hyp)
            totals[metric][0] += distance(reference, candidate)
            totals[metric][1] += len(reference)
    return {
        "pages": count, "failed_pages": failures,
        "metrics": {
            metric: {"edits": edits, "reference_tokens": size, "rate": edits / size if size else None}
            for metric, (edits, size) in totals.items()
        },
    }


def evaluate_jsonl(path: Path) -> dict:
    with path.open(encoding="utf-8") as stream:
        return evaluate(json.loads(line) for line in stream if line.strip())


MAX_TEXT_BYTES = 1024 * 1024


def normalize_corpus(text: str) -> str:
    return " ".join(ud.normalize("NFC", text.replace(ZWNJ, "").replace(ZWJ, "")).split())


def read_utf8(path: Path) -> str:
    with path.open("rb") as stream:
        payload = stream.read(MAX_TEXT_BYTES + 1)
    if len(payload) > MAX_TEXT_BYTES:
        raise ValueError(f"{path}: exceeds the {MAX_TEXT_BYTES}-byte text limit")
    try:
        return payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path}: invalid UTF-8 at byte {exc.start}") from exc


@dataclass(frozen=True)
class Prediction:
    path: Path
    text: str

    @classmethod
    def read(cls, path: Path) -> Optional["Prediction"]:
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(mode):
            raise ValueError(f"{path}: prediction must be a regular file")
        return cls(path, read_utf8(path))


@dataclass(frozen=True)
class EvaluationRow:
    id: str
    reference_characters: int
    reference_words: int
    character_edits: int
    word_edits: int
    cer: float
    wer: float
    missing: bool
    suspected_truncation: bool


@dataclass(frozen=True)
class EvaluationReport:
    pages: int
    cer: float
    wer: float
    per_page: list[EvaluationRow]


def _corpus_distance(reference, hypothesis) -> int:
    # Remove shared edges before the quadratic edit calculation.
    start = 0
    end_ref, end_hyp = len(reference), len(hypothesis)
    while start < min(end_ref, end_hyp) and reference[start] == hypothesis[start]:
        start += 1
    while start < min(end_ref, end_hyp) and reference[end_ref - 1] == hypothesis[end_hyp - 1]:
        end_ref -= 1
        end_hyp -= 1
    return distance(reference[start:end_ref], hypothesis[start:end_hyp])


def evaluate_dataset(dataset: "EvaluationDataset", predictions: Path) -> EvaluationReport:
    if not predictions.is_dir():
        raise ValueError(f"{predictions}: predictions directory is missing or is not a directory")
    rows = []
    for page in sorted(dataset.pages, key=lambda page: page.id):
        prediction = Prediction.read(predictions / page.reference.name)
        ref = normalize_corpus(read_utf8(page.reference))
        if not ref:
            raise ValueError(f"{page.reference}: reference is empty after normalization")
        hyp = normalize_corpus(prediction.text) if prediction else ""
        ref_words = ref.split()
        characters = _corpus_distance(ref, hyp)
        words = _corpus_distance(ref_words, hyp.split())
        rows.append(EvaluationRow(
            page.id, len(ref), len(ref_words), characters, words,
            characters / len(ref), words / len(ref_words), prediction is None,
            prediction is not None and 5 * len(hyp) < 4 * len(ref),
        ))
    return EvaluationReport(
        len(rows),
        sum(row.character_edits for row in rows) / sum(row.reference_characters for row in rows),
        sum(row.word_edits for row in rows) / sum(row.reference_words for row in rows),
        rows,
    )
