# Feature Specification: PDF Page Routing and Hindi OCR Evaluation

**Feature Branch**: Unassigned

**Created**: 2026-11-28

**Status**: Draft

**Input**: indic-ocr v0.1 routes PDF pages individually and evaluates Hindi OCR predictions against a separate 20-page reference set.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Process a PDF page by page (Priority: P1)

A user extracts text from a PDF that may contain native text, scanned pages, or both. They get text in page order and can see why each page used native text or OCR.

**Why this priority**: Mixed documents require different extraction paths within the same file.

**Independent Test**: Process a native-text PDF, a scanned PDF, and a mixed PDF with Hindi and English text. Compare the routes and recorded reasons with the known page contents.

**Acceptance Scenarios**:

1. **Given** a page with usable native Hindi and English text, **when** the PDF is processed, **then** the page uses native text and the record explains why.
2. **Given** a scanned page with no usable native text, **when** the PDF is processed, **then** it uses OCR and the record identifies the missing or unusable text.
3. **Given** a PDF containing usable native text, a scan with a selectable page number, and a page with a garbled text layer, **when** processed, **then** it uses native text for the first page and OCR for the other two, with one decision record per page in original order.
4. **Given** a page that requires OCR, **when** OCR fails, **then** the page keeps its routing record and the failure is visible in the result.

---

### User Story 2 - Score Hindi OCR predictions (Priority: P2)

An evaluator supplies a directory of predictions from any OCR producer and compares it with 20 printed Hindi book pages. They can see overall and per-page error rates and identify outputs that are missing or appear cut short.

**Why this priority**: A fixed reference set makes runs comparable, and per-page results show where errors come from.

**Independent Test**: Score a complete set of exact reference copies, then score a set with one omitted file and one deliberately shortened prediction.

**Acceptance Scenarios**:

1. **Given** 20 predictions that match their references after normalization, **when** scored, **then** the report has 20 rows, zero character error rate (CER) and word error rate (WER) for every page and overall, and no missing or truncation flags.
2. **Given** one missing prediction, one present empty prediction, and one prediction containing only the first half of its reference, **when** scored, **then** all 20 pages contribute to the metrics and retain their rows. The absent file is marked missing and scores 100% on both metrics. The empty file and the half-page prediction are flagged as suspected truncation.
3. **Given** a prediction with one extra character in a reference word and no change to word boundaries, **when** scored, **then** its row reflects one character edit and one word edit, and both edits contribute to the corresponding overall rates.
4. **Given** a separate local evaluation ZIP, **when** the dataset is prepared, **then** all 20 page IDs have an image and a nonempty line-joined reference, and local attribution identifies the source and CC BY 4.0 licence.

### Edge Cases

- Blank pages take the OCR route when they have no usable native text. An empty successful result is valid for a blank page.
- A native text layer that covers only a header, footer, or page number on a scanned body is insufficient. Both Hindi and English count as usable text when they represent the page content.
- Extra prediction files have no corresponding reference and do not change the scores. A missing predictions directory, unreadable matched file, or invalid evaluation set produces an actionable error instead of a misleading report.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001** — Independently route every readable PDF page to native extraction or OCR. Return page text in original page order.
- **FR-002** — Apply a reference-free usability check that accepts readable native Hindi, English, or mixed Hindi/English text representing the page content. Route absent, whitespace-only, garbled, or incomplete native text to OCR. OCR must support printed Hindi and English on the same page.
- **FR-003** — Record a one-based page number, selected route, and reason for every processed page, including pages whose extraction fails. Surface extraction failures with the affected page number.
- **FR-004** — Use a separately supplied local ZIP containing the 20 CC BY 4.0 printed Hindi book page images and their matching UTF-8 line-joined text references. Require 20 distinct page IDs with one image and one nonempty reference each. Verify and record source, attribution, and licence locally before use.
- **FR-005** — Accept any caller-supplied local predictions directory containing UTF-8 text files. Match files by reference filename and use the reference set to determine which pages to score.
- **FR-006** — Preserve the existing scorer’s normalization and scoring conventions. For both texts, first strip U+200C and U+200D, then apply Unicode NFC, then collapse whitespace and trim it at the ends. Compute CER over normalized Unicode code points and WER over whitespace-delimited words using minimum edit counts. Divide by the corresponding reference count for each page. Compute overall rates by dividing total edits by total reference counts.
- **FR-007** — Report overall CER and WER, evaluated page count, and a result for each reference page with its ID, CER, WER, missing flag, and suspected truncation flag. Score missing files as empty predictions and flag present predictions that fall below the documented length threshold.
- **FR-008** — Run routing, OCR, and evaluation locally with networking disabled and with no telemetry. Process at most one OCR page at a time, keep at most one OCR engine loaded, and run successfully on a machine with 945 MB of RAM for every CPU tier. Use dependencies and assets that meet the project’s licence requirements.

### Key Entities *(include if feature involves data)*

- **PDF page** — An ordered page with rendered content and an optional native text layer.
- **Page routing record** — Page number, selected extraction route, and reason.
- **Evaluation page** — A stable page ID, printed-page image, line-joined reference transcription, and source attribution.
- **Prediction** — A page’s candidate UTF-8 transcription from any producer.
- **Evaluation report** — Overall error rates and the per-page rates and completeness flags.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001** — Across the native, scanned, and mixed PDF acceptance fixtures, every page follows its expected route and has one understandable routing reason. On an agreed clearly printed mixed-language fixture, the output contains expected Hindi and English sample words.
- **SC-002** — A valid 20-page dataset yields exactly 20 result rows. Exact predictions yield zero error rates and controlled edits produce the expected per-page and overall rates.
- **SC-003** — A run with the missing, empty, and half-page predictions in the acceptance scenario identifies all three by page ID and still includes all 20 pages in the aggregate.
- **SC-004** — Both primary user scenarios complete with networking disabled, and OCR succeeds on a 945 MB machine for each CPU tier.

## Assumptions

- Suspected truncation means a present prediction contains fewer than 80% of the reference’s normalized character count. This length check indicates possible missing content. An absent file receives the missing flag.
- Prediction filenames use the dataset’s reference basenames. The corpus is supplied separately and scoring does not depend on how predictions were generated.
- The supplied local scorer at `/tmp/score.py` provides the scoring baseline. The separate ZIP and accompanying attribution are dependencies for dataset verification. Release acceptance uses this corpus to verify scoring behavior and report quality without imposing an OCR accuracy threshold for v0.1.
