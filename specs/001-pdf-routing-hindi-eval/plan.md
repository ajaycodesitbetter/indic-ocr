# Implementation Plan — PDF Page Routing and Hindi OCR Evaluation

**Feature** `001-pdf-routing-hindi-eval` · **Workspace branch** `master` · **Date** 2026-11-28 · **Spec** [spec.md](spec.md)

## Summary

Extend the existing CLI with an explicit route decision per PDF page and an offline evaluator for a separately supplied 20-page printed Hindi corpus. Use pypdfium2 for PDF inspection, native extraction and rendering. Reuse Tesseract `hin+eng` for tier 1. Keep tier 2 as a stub and reserve PaddleOCR-VL for a separate Kaggle T4 experiment.

## Technical Context

| Area | Design |
| --- | --- |
| Runtime | Python 3.9 on Linux, existing `indic_ocr` package and CLI |
| Dependencies | Python 3.9-compatible pypdfium2 and Pillow, local Tesseract executable with `hin` and `eng` traineddata, standard-library corpus scoring |
| Storage | Local PDFs and images, Markdown and JSON results, local evaluation ZIP and attribution, prepared manifest and separate UTF-8 predictions |
| Testing | Existing pytest and ReportLab fixtures, added routing and corpus acceptance cases, real bilingual Tesseract smoke test |
| Operating constraints | Networking disabled, zero telemetry, no PyMuPDF, one page and one OCR engine at a time, successful CPU runs on a 945 MB RAM machine |
| Scope | PDF routing, corpus preparation and scoring, Python 3.9 compatibility. Existing image and JSONL interfaces remain supported |

## Constitution Check

| Gate | Before design | After design and acceptance evidence |
| --- | --- | --- |
| I. Local and offline | Local dependencies and data | Validate both workflows on a host with networking disabled |
| II. Licence hygiene | Approved licence families and explicit exclusion of PyMuPDF and MinerU | Review exact distributed dependencies and local assets before use. Dataset release acceptance requires verified attribution and CC BY 4.0 terms |
| III. Bounded memory | One page and one engine | Bound raster allocation and serialize invocations. Measure actual success on 945 MB RAM with no swap, including the Tesseract child. Tier 2 stub allocates no model |
| IV. OCR quality evaluation | Reference-free routing and reference-based evaluation | Validate route decisions with fixtures and scorer behavior with exact, missing, truncated and edited predictions |
| V. Test-first | Required for code changes | In implementation, verify new tests fail as expected before changing code, then run the full suite on 3.9 |
| VI. Owner approval | Planning only | Any future push or publication requires explicit approval for that action |

The design passes the constitution check. Offline runtime, memory and asset evidence remain implementation acceptance gates.

## Project Structure

- `indic_ocr/pdf.py` and `quality.py` supply native text and coverage evidence using existing text, geometry and structural checks.
- `indic_ocr/cascade.py` records the PDF page route and handles page-local failures. Preserve region diagnostics, pixel coordinates and line attribution while streaming pages.
- `indic_ocr/engines.py` supplies the existing bounded Tesseract subprocess and default VLM stub.
- `indic_ocr/eval.py` shares Levenshtein distance between legacy and corpus modes. Place ZIP and manifest validation in `indic_ocr/dataset.py`.
- `indic_ocr/cli.py` adds corpus preparation and directory scoring to the existing commands.
- `tests/test_ocr.py`, `tests/test_eval.py` and `pyproject.toml` are future implementation touchpoints for regression cases and 3.9 compatibility.

## Phase 0 — Research

[research.md](research.md) records local evidence and decisions. Verify exact 3.9-compatible wheel versions and archive member names against the supplied assets during implementation.

## Phase 1 — Design and contracts

1. Decide PDF routes from native plausibility and body coverage before invoking OCR. Attach a page-level decision to existing output and retain it through OCR failure.
2. Validate and stage the corpus locally. Drive deterministic directory scoring from its manifest and report both completeness flags and edit rates across all 20 pages.
3. Validate the two workflows on Python 3.9 offline, with a real CPU-tier run under the memory constraint.

See the [data model](data-model.md), [CLI and output contract](contracts/cli.md) and [quickstart](quickstart.md).
