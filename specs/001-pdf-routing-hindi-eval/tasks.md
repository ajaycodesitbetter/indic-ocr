---
description: "Implementation tasks for PDF page routing and Hindi OCR evaluation"
---

# Tasks for PDF Page Routing and Hindi OCR Evaluation

**Input** — [Specification](spec.md), [implementation plan](plan.md), [research](research.md), [data model](data-model.md), [CLI contract](contracts/cli.md), and [offline acceptance](quickstart.md).

Tasks marked [P] can run alongside the tasks identified in the parallel examples once their prerequisites are complete. Field references use the CLI field names where the data model describes a field in prose.

## Phase 1 · Setup

- [ ] T001 Verify the offline Python 3.9 runtime, build and test wheelhouse, including PDFium text, nested-object and rendering APIs, and review exact dependency, PDFium, Tesseract and traineddata licences before use. Record versions, sources and licences in `README.md` and stage both Tesseract languages as described in `specs/001-pdf-routing-hindi-eval/quickstart.md`.

## Phase 2 · Foundational

- [X] T002 Add Python 3.9 import and console entry point smoke coverage in `tests/test_ocr.py` and capture the expected installation or runtime failure against the starting project.
- [X] T003 Set the Python requirement and compatible dependency ranges in `pyproject.toml`, and make runtime annotations compatible across `indic_ocr/__init__.py`, `indic_ocr/cli.py`, `indic_ocr/cascade.py`, `indic_ocr/pdf.py`, `indic_ocr/quality.py`, `indic_ocr/engines.py` and `indic_ocr/eval.py` as needed. Confirm offline installation and the smoke check pass before starting either story.

On Python 3.9.25, the starting project failed to import because `Line.box`
evaluated a type union at runtime, and pip rejected its wheel because it
required Python 3.12. The updated wheel installed with `--no-index` from
cached wheels, and the import and installed console smoke tests passed.

## Phase 3 · User Story 1 — Process a PDF page by page (P1)

**Goal** — Return ordered PDF text with a route, reason and outcome for each readable page.

**Independent test** — Run native, scanned and mixed PDFs and confirm native, OCR and native/OCR/OCR routes respectively. Check readable route reasons, the expected Hindi and English words, and ordered Markdown and JSON. Inject an OCR failure and confirm that the failed page keeps its route and subsequent pages still appear.

### Tests first

- [X] T004 [P] [US1] Add PDF fixture and output contract cases in `tests/test_ocr.py` for native Hindi, English and mixed text, scanned and blank pages, a mixed PDF with selectable marginal text and a garbled layer, sparse and illustrated native pages, readable scan overlays, and rotation. Cover page order, numbered JSON, reason/status values, page-local failure with continued output and stderr, fatal unreadable input and output errors, and preserved image output and line/region provenance. Run against starting code and record expected failures.
- [X] T005 [US1] Extend `tests/test_ocr.py` with bounded large-page raster and coordinate checks, serial page and engine invocation checks, model-free tier 2 diagnostics and a real `hin+eng` smoke test protecting Devanagari through English refinement. Run against starting code and record expected failures for changed behavior.

### Implementation

- [X] T006 [P] [US1] Expose PDFium text, page geometry, raster object bounds and inspection/renderability evidence in `indic_ocr/pdf.py`. Bound raster allocation before rendering, reduce nominal 300 DPI as needed, and remap boxes using the actual scale. Implement `PDFPage.index`, `PDFPage.display_dimensions`, `PDFPage.native_text` and `PDFPage.region_bounds` from `data-model.md` under “PDF page and routing record.”
- [X] T007 [P] [US1] Implement the reference-free native text usability and body coverage decision in `indic_ocr/quality.py` against the PDF evidence described in the plan. Reuse existing legacy-font, private-use and replacement-character signals, and use named thresholds for margin, body and raster coverage.
- [X] T008 [P] [US1] Verify or adjust `indic_ocr/engines.py` so OCR uses the existing single-threaded `hin+eng` subprocess and serial English refinement, preserves Devanagari, and retains model-free tier 2 behavior and skipped-attempt diagnostics.
- [X] T009 [US1] Select the page route before OCR in `indic_ocr/cascade.py`. Use region OCR for an isolatable scan body and whole-page fallback when needed. Preserve usable native lines, pixel coordinates and provenance, serialize page and engine processing, and retain the route and any partial text on page-local failure. Implement `PageRoutingRecord.page`, `PageRoutingRecord.route`, `PageRoutingRecord.reason`, `PageRoutingRecord.status` and `PageRoutingRecord.error` from `data-model.md` under “PDF page and routing record,” using the exact values in `contracts/cli.md`.
- [X] T010 [US1] Serialize routing in numbered UTF-8 JSON and keep Markdown sections in original order in `indic_ocr/cli.py`. Report page-local OCR failures on stderr with the page number and preserve the exit and image-output behavior in `contracts/cli.md`.
- [X] T011 [US1] Run the PDF cases in `tests/test_ocr.py` and the PDF quickstart in `specs/001-pdf-routing-hindi-eval/quickstart.md`, including the bilingual fixture with local traineddata.

**Phase 3 verification** — Before implementation, the new PDF contract tests
failed on missing route records, unexpected OCR on native pages and unhandled
inspection errors. The second run also reproduced skipped rendering on a large
page and a higher-confidence English line replacing Devanagari. On Python
3.9.25, the installed CLI passed the native, scan and mixed quickstart cases
using the local Tesseract `hin` and `eng` traineddata. Set
`INDIC_OCR_BILINGUAL_FIXTURE` to the local bilingual PNG containing `भारत`
and `scanned test` to include the real OCR smoke in pytest.

## Phase 4 · User Story 2 — Score Hindi OCR predictions (P2)

**Goal** — Prepare the local Hindi corpus and score caller-supplied predictions with aggregate and per-page metrics and completeness flags.

**Independent test** — Prepare the 20-pair ZIP with verified local attribution, then score exact copies, missing/empty/half-length predictions and one within-word insertion. Check the 20 rows, flags, edit totals and aggregate rates, and confirm invalid inputs produce actionable errors.

### Tests first

- [X] T012 [P] [US2] Add preparation and directory-scoring contract tests in `tests/test_eval.py` using a synthetic 20-pair ZIP. Cover attribution and preserved reference lines, malformed mappings and manifests, unsafe paths and symlinks, ID/name collisions, duplicate or corrupt members, invalid images and references, bounded extraction, and keeping a fresh output path unpublished on failure.
- [X] T013 [US2] Extend `tests/test_eval.py` with golden scoring and CLI cases for exact copies, normalization order, missing/empty/half-length predictions, the exact 80% boundary, ignored extras, controlled insertions and weighted rates, invalid UTF-8 and absent prediction directories, and legacy JSONL metrics. Run both new US2 test groups against the starting code and record expected failures.

### Implementation

- [X] T014 [P] [US2] Implement ZIP and manifest validation and atomic preparation of a fresh dataset directory in `indic_ocr/dataset.py` per `contracts/cli.md`. Verify mapped regular members and image integrity, bound extraction, preserve UTF-8 reference lines, validate prepared paths and references on reload, and record local attribution. Implement `EvaluationDataset.pages`, `EvaluationDataset.attribution`, `EvaluationPage.id`, `EvaluationPage.image` and `EvaluationPage.reference` from `data-model.md` under “Evaluation dataset and prediction.” Apply the approved corpus normalization when checking references for emptiness.
- [X] T015 [P] [US2] Implement corpus normalization and scoring over validated page entries in `indic_ocr/eval.py`. Expose corpus normalization for the dataset validator and reuse existing Levenshtein distance while preserving legacy JSONL normalization and metrics. Implement `Prediction.path` and `Prediction.text` from `data-model.md` under “Evaluation dataset and prediction.” Implement `EvaluationReport.pages`, `EvaluationReport.cer`, `EvaluationReport.wer`, `EvaluationReport.per_page`, and `EvaluationRow.id`, `EvaluationRow.reference_characters`, `EvaluationRow.reference_words`, `EvaluationRow.character_edits`, `EvaluationRow.word_edits`, `EvaluationRow.cer`, `EvaluationRow.wer`, `EvaluationRow.missing` and `EvaluationRow.suspected_truncation` from `data-model.md` under “Evaluation report” and “Evaluation dataset and prediction.”
- [X] T016 [US2] Wire `prepare-eval` and `eval DATASET_DIR --predictions PREDICTIONS_DIR` in `indic_ocr/cli.py` with the JSON schema, stderr diagnostics and exit behavior in `contracts/cli.md`. Preserve `eval MANIFEST.jsonl`.
- [X] T017 [US2] Run `tests/test_eval.py`, then verify the separately supplied ZIP, its member mapping, source and CC BY 4.0 attribution before running the exact, edge and edited prediction scenarios in `specs/001-pdf-routing-hindi-eval/quickstart.md`. Record Merkel-Hilf and Peshcherova, DOI `10.11588/data/EGOKEI`, and CC BY 4.0 in the prepared manifest. Verify that scoring strips U+200C and U+200D first, then applies NFC, then collapses whitespace and trims.

**Phase 4 verification** — The test-first run produced 28 expected failures
because the new CLI commands were unavailable, with all four legacy tests
passing. After implementation, all 32 evaluator tests passed. Offline acceptance
verified the ZIP CRCs, matched all 20 pairs to the supplied manifest, and
confirmed the prepared files preserved the member bytes. The prepared manifest
records the operator-supplied CC BY 4.0 attribution to Merkel-Hilf and
Peshcherova and source DOI `10.11588/data/EGOKEI`. Exact, edge, and single-edit
scenarios matched the bundled scorer, which strips U+200C and U+200D first, then applies NFC, then collapses whitespace and trims. The
single insertion yielded CER `1/14149` and WER `1/2520`. Invalid input cases
returned nonzero with diagnostics.

## Phase 5 · Polish and cross-cutting acceptance

- [X] T018 [P] Run the full Python 3.9 suite in `tests/test_ocr.py` and `tests/test_eval.py` and complete both CLI workflows with networking disabled and local wheels, models and data. Record the environment, results and any outstanding acceptance evidence in `specs/001-pdf-routing-hindi-eval/quickstart.md`.
- [X] T019 [P] **Done with waiver.** Mixed, scanned, multipage and large-raster OCR acceptance ran offline with host swap enabled. The owner intentionally **SKIPPED** the swap-disabled run because the sampled process-tree RSS peak (301 MiB including Tesseract) was well within RAM on the 945 MB target host and disabling host swap risks a hang. No system change was made. [Memory results and waiver](acceptance-memory.md)

## Dependencies and execution order

```text
Setup → Foundation → US1 → Cross-cutting acceptance
                   ↘ US2 ↗
```

- US1 proceeds T004 → T005 → T006/T007/T008 → T009 → T010 → T011.
- US2 proceeds T012 → T013 → T014/T015 → T016 → T017. Agree on the validated page-entry shape and corpus normalization interface from the design before starting T014 and T015 together. Dataset validation uses that normalizer at integration.
- US1 and US2 each depend on the shared foundation. Their core modules can proceed independently. Sequence edits to `indic_ocr/cli.py` so T010 and T016 do not overlap. T004 and T012 can run together, with T005 and T013 following their respective first test tasks.
- Supply the licensed corpus ZIP and mapping for T017 and T018, and the constrained host for T019. Both acceptance tasks follow the story work and write separate evidence files.

## Parallel examples

- **US1** — After the expected failures are recorded, work on PDF evidence and raster limits in T006, native quality decisions in T007, and bilingual engine behavior in T008.
- **US2** — After the expected failures are recorded, work on corpus validation in T014 and scoring in T015 using the agreed interface.

## Implementation strategy

Deliver US1 as the MVP after its independent PDF checks pass. Add US2 as the next increment and verify its scoring with predictions from any producer. Complete the common offline and memory acceptance checks before treating the feature as release-ready.
