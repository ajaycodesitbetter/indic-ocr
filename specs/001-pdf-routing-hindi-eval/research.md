# Research — PDF page routing and Hindi OCR evaluation

Findings come from the existing package, tests, licence notes in README.md, scoring docs, and the local scorer named in the spec. Dependency versions and corpus contents require validation against the offline implementation environment.

## Python 3.9 and dependency compatibility

**Decision.** Retain the package and console script. In implementation, update the Python requirement, make runtime annotations 3.9-compatible, and test imports, installation, and the suite on 3.9 using compatible offline wheels. Check metadata and the actual PDFium APIs in the chosen wheel, especially text rectangles, nested objects, and rendering. Review the selected wheels, PDFium notices, build/test dependencies, Tesseract and both traineddata files for compatible licences before use.

**Rationale.** The current metadata requires 3.12 or later and existing modules evaluate PEP 604 type unions. The installed pypdfium2 5.15.2 wheel declares Python >=3.6 and imports on the local Python 3.9 interpreter. Installed Pillow 13.0.0, pytest 9.2.0, ReportLab 5.1.2 and Hatchling 1.33.0 require newer Python versions. Resolve 3.9-compatible alternatives and their transitive dependencies from the offline wheelhouse. The repo lists Apache-2.0 for pypdfium2 and Tesseract, BSD-style terms for PDFium, and HPND for Pillow. These notes are a starting point for reviewing the exact distributions.

**Alternatives considered.** Retaining the 3.12 floor conflicts with the runtime target. A second PDF library adds a dependency, and PyMuPDF is constitutionally excluded.

## Page decision and bounded OCR

**Decision.** Use existing PDFium text, object bounds and structural checks. Accept pages with usable native content unless evidence indicates missing scan body text. Use page-relative body and margin geometry, dominant raster bounds and usable text overlay to distinguish a scan with only marginal text from a page with readable body text and illustrations. Reuse existing legacy font, private-use and replacement-character signals. Keep thresholds in named constants and verify native, sparse, illustrated, overlaid, rotated, scanned and garbled fixtures. Prefer the current region pipeline inside the selected OCR route when it can isolate the scanned body, with a whole-page fallback when native text is absent or scan geometry is insufficient for a crop.

**Rationale.** Page text length alone confuses short native pages with scans that contain selectable page numbers. Reference-free heuristics can still miss incomplete or plausibly encoded garbage. Page decisions should remain distinct from which tier supplied an individual line after fallback.

**Alternatives considered.** File-level routing fails mixed PDFs. Always applying whole-page OCR discards useful native lines and adds OCR work.

**Decision.** Reuse the existing Tesseract subprocess with `hin+eng` as the primary pass and retain the existing serial English refinement, with bilingual fixtures guarding against substitutions that remove Devanagari. Reuse lazy grayscale rendering, single-threaded subprocess execution and preallocation pixel limits. Begin at the existing nominal 300 DPI. If the projected PDF raster exceeds the cap, choose a lower scale within the cap, remap boxes at that scale and record actual DPI. Measure the full process tree on the target host. Keep the default tier 2 stub and its diagnostics. PaddleOCR-VL evaluation on a free Kaggle T4 belongs to a separate experiment outside delivery and runtime acceptance.

**Rationale.** Existing compatibility tests cover English refinement, image input, rotation and injectable test engines. The local Tesseract installation lists both traineddata languages. A stub loads no model. Large pages and concurrent bitmap copies still require full RAM validation.

**Alternatives considered.** Parallel page batching or a resident VLM would increase memory use and alter the release scope.

## Corpus preparation and scoring

**Decision.** Validate a local ZIP and accompanying attribution into a manifest-backed 20-page dataset. Map explicit image and reference members to IDs, allowing the owner-supplied archive layout to vary. Use the verified manifest to drive directory scoring. Implement the corpus normalization independently from the legacy JSONL normalization and reuse the pure-Python edit distance.

**Rationale.** The supplied scorer first strips U+200C and U+200D, then applies NFC, then collapses whitespace and trims. Stripping joiners first lets NFC reorder combining marks across the removed characters. The existing JSONL mode preserves ZWNJ for akshara boundaries and has callers expecting that behavior. The supplied scorer establishes the CER/WER math. The feature adds strict corpus validation, per-page WER and truncation reporting. The actual ZIP and attribution were unavailable for verification during planning.

**Alternatives considered.** Changing the legacy normalizer in place would alter akshara results. Matching by the predictions directory would omit missing pages. Guessing a fixed archive layout or inventing attribution would risk pairing or crediting pages incorrectly.
