# Indic OCR

> **Status: public, MIT licensed, work in progress.** See [Licence](#licence).

Indic OCR is a local Python 3.9 CLI for PDFs and scanned images, with a structural quality gate for Hindi and mixed Hindi–English text.

## Quick start

Needs Python 3.9 or newer and Tesseract 4 or 5 with the `hin` and `eng` language data (on Ubuntu or Debian: `sudo apt install tesseract-ocr tesseract-ocr-hin`). Checked end to end on Python 3.10 and Tesseract 4.1.1.

```sh
git clone https://github.com/ajaycodesitbetter/indic-ocr && cd indic-ocr
python3 -m venv .venv && . .venv/bin/activate
python -m pip install -e '.[test]'
tesseract --list-langs                      # must list eng and hin

indic-ocr run page.jpg --out out            # image, PDF, or a folder of images
cat out/page.jpg/document.md                # the text; page-0001.json has lines, engines, gate checks
indic-ocr store ocr.db page.jpg out/page.jpg
indic-ocr search ocr.db "संदेह"              # full-text search over stored pages
indic-ocr export ocr.db pages.jsonl
python -m pytest -q
```

Without a system Tesseract, download `hin.traineddata` and `eng.traineddata` from
[tessdata_fast](https://github.com/tesseract-ocr/tessdata_fast) into a folder, copy Tesseract's `configs/tsv` file next to them
(`mkdir -p tessdata/configs`; the file ships with the Tesseract package, for example in `/usr/share/tesseract-ocr/4.00/tessdata/configs/`)
and run `export TESSDATA_PREFIX=$PWD/tessdata`. Without the `configs/tsv` file the run prints `invalid Tesseract TSV header` and writes empty pages.

Other commands: `indic-ocr eval pages.jsonl` scores predictions against reference text.

The initial dependency download needs network access once. OCR and evaluation
run offline. With a staged wheelhouse, install entirely offline using
`python -m pip install --no-index --find-links "$WHEELHOUSE" 'indic-ocr[test]'`.
That command expects the Indic OCR wheel and the runtime and test dependency
wheels in `$WHEELHOUSE`. To install from the checkout offline, use
`python -m pip install --no-index --find-links "$WHEELHOUSE" -e '.[test]'` with
a wheelhouse that also includes the Python 3.9 build dependencies.

`run` accepts a PDF, a Pillow-readable image, or a directory of supported images (BMP, GIF, JPEG, PNG, TIFF, WebP). Images in a directory are processed in filename order, each in its own output subdirectory. Every document has a `document.md` and one `page-NNNN.json` per page or image frame. Use a fresh output directory when the inputs or page counts change.

## Run it as a service

One document in, page JSON or Markdown out. Same pipeline as the CLI, with an upload and page cap so a stranger cannot tie up the machine.

```sh
python -m pip install -e '.[serve]'
indic-ocr serve --port 8000                     # --host 0.0.0.0 in a container, --max-pages 20 default
curl -s -F file=@page.jpg -F lang=auto http://127.0.0.1:8000/ocr | jq '.pages[0].text'
curl -s -F file=@scan.pdf -F output=markdown http://127.0.0.1:8000/ocr   # the document, warnings inline
curl -s http://127.0.0.1:8000/health            # Tesseract version and language data
```

`/` serves a one-file upload form for trying it in a browser. `POST /ocr` takes `file` plus optional `lang` (`auto`, `hin+eng`, `eng`, `hin`), `output` (`json`, `markdown`), `autocontrast`, `preprocess`, `min_confidence` and `page_limit`; it answers 400 for a file type it cannot read, 413 over the upload cap, 422 for a bad parameter or an unreadable PDF. A page that fails the quality gate comes back with its warnings and is counted in `needs_review`.

Docker:

```sh
docker build -t indic-ocr .
docker run --rm -p 8000:8000 indic-ocr
```

The image installs Tesseract with the `hin` and `eng` data and runs as a non-root user.

## Hindi scoreboard (20 pages)

All systems read the same 20 Hindi page images and are scored against the same reference text. Lower is better. CER is character error rate, WER is word error rate, both over the whole set (14,149 reference characters, 2,520 reference words).

| Rank | System | CER | WER | Speed | Notes |
| --- | --- | --- | --- | --- | --- |
| 1 | PaddleOCR-VL 1.6 | **0.379** | 0.481 | ~12.5 s/page, T4 GPU | 1024 max new tokens, float16, no truncated pages. Apache-2.0. |
| 2 | WigtnOCR-2B (Qwen3-VL-2B) | 0.424 | 0.607 | ~55-120 s/page, T4 GPU | Some pages hit the 1024-token cap. Trained for Korean, English and Chinese, so Hindi is untrained. Apache-2.0 per its card. |
| 3 | Tesseract `hin+eng` (this repo's Tier 1) | 0.426 | 0.608 | 17-32 s/page, VM CPU | Tesseract 4.1.1 with `tessdata_fast` (4.1.0 language data). Peak 123-206 MiB per page. The baseline to beat. |
| 4 | PaddleOCR-VL 0.9B (earlier version), 512 tokens | 0.428 | 0.575 | n/a | 10 of 20 pages truncated. At 1024 tokens it scored worse (CER 0.512, WER 0.687, 3 truncated). |
| 5 | Arjuna-OCR (detector + recogniser only) | 0.478 | 0.534 | ~3 s/page, T4 GPU | Fastest. Its AGPL-3.0 layout model was not used. Best WER after PaddleOCR-VL 1.6 and the 0.9B run, but a worse CER than Tesseract. |
| 6 | OpenDoc-0.1B | 3.872 | 4.050 | ~72 min total | Chinese and English only. It invented text on Hindi pages. Not usable for Hindi. |
| n/a | Falcon-OCR | none | none | n/a | Could not run. Its FlexAttention path crashes on the free T4. No Hindi support claimed. |
| 7 | TeleOCR | 1.469 | 1.437 | n/a | Chinese and English only. 13 of 20 pages hit the token cap. Its repository has no licence file, although it is tagged Apache-2.0. Not usable for Hindi. |
| n/a | OvisOCR2 | none | none | n/a | Not run. It needs vLLM, which was not available on the free T4 setup. Its model card names no Hindi. |

CERs above 1 (OpenDoc, TeleOCR) mean the model produced more wrong text than the page holds.

### Read these caveats before quoting any number

- **Only 20 pages.** Differences of a few points are within the noise of a set this small. Treat the order of ranks 2 to 4 as a tie.
- **One dataset, one kind of page.** The pages are noisy older scans, not clean modern print. A model with a high clean-print claim can score worse here. Do not assume the order holds elsewhere.
- **Free hardware only.** The vendor models ran on a free Google Colab T4, and speeds depend on that queue and runtime. Tesseract ran on the 945 MB Oracle VM (2 vCPUs). Speeds are not a controlled comparison.
- **Vendor models run as-is.** No fine-tuning and no prompt search beyond what was needed to make each model run (for example `sdpa` attention, float16, `use_cache=True`, a 2400 px page thumbnail, 1024 max new tokens). Scores could move with other settings. The 0.9B model got worse when the token limit was raised, which shows how sensitive the setup is.
- **Two scorers.** The Tesseract numbers come from `indic-ocr eval` and an independent scorer, which agreed. The vendor model numbers come from the Colab run's own scorer on the same pages, and have not been re-run through `indic-ocr eval` here. Normalisation may differ slightly.
- **Truncation.** Some systems hit the generation limit on long pages. Truncated pages are counted in the score, not removed.
- **No error bars** and no repeat runs.

## Held-out check (182 pages)

The 20-page scoreboard is a subset of the heiDATA printed Devanagari ground truth (same DOI, CC BY 4.0). This check runs the two main engines on 190 pages from that source which are not in the scoreboard. The model stopped at a 50-minute budget after 182 pages, so the comparison is paired on the same 182 pages; the 8 pages it did not reach are `saktidharasukla1930_03` to `_10`. One free Colab T4 run, about 81 minutes in total.

| Engine | CER | WER |
| --- | --- | --- |
| PaddleOCR-VL 1.6 (`--model-first --lang auto`) | **0.380** | **0.576** |
| Tesseract `hin+eng` | 0.446 | 0.695 |

Per page the model wins 141, Tesseract wins 32, and 9 tie. That is 6.6 points lower CER, about 15% fewer character errors. The model is worse on two books: giridharadasa (0.589 vs 0.422, 12 pages) and jnanadasa (0.455 vs 0.436, 10 pages).

Caveats:

- Single run, no error bars.
- Same publisher and era as the scoreboard (Naval Kishore Press letterpress, 1890-1955; Hindi, Sanskrit, Braj and Awadhi mix), so this says nothing about modern print.
- The model ran as-is (1024 max new tokens, no tuning), about 16 s/page on the T4 once loaded.
- Ground truth is human transcription from heiDATA (CC BY 4.0, DOI `10.11588/DATA/EGOKEI`); the data is not part of this repository.

## Pipeline results with the Tier 2 model (Kaggle T4)

Run through this repository's own pipeline (`indic-ocr run --vlm paddleocr-vl --model-first --lang auto`) and scored with `indic-ocr eval`. One private Kaggle GPU run, 38 pages in 10.6 minutes including setup and model download.

| Set | Tesseract tier | PaddleOCR-VL 1.6 | Gate-escalated mix |
| --- | --- | --- | --- |
| Hindi, 20 pages (CER / WER) | 0.426 / 0.608 | **0.378 / 0.494** | 0.381 / 0.535 |
| English, 18 Wikisource pages (micro CER) | 0.210 (`--lang auto`), 0.278 (`hin+eng`) | **0.182** | 0.210 |

"Gate-escalated mix" means: keep the Tesseract result when the quality gate passes, and use the model only on pages that fail it. On Hindi the gate failed 13 of 20 pages, so the model ran on 65% of pages for almost the same CER as running it on all of them. On English the gate passed all 18 pages, so nothing was escalated. The gate checks Devanagari structure (matras, viramas, script ratio), so it cannot see ordinary English recognition errors. `--min-confidence N` adds an opt-in check on mean Tesseract word confidence. On the 18 English pages, `--min-confidence 87` would send 3 of 18 pages to the model and give micro CER 0.190 (all pages 0.182, none 0.210). That threshold was picked on these same 18 pages, so treat it as a first estimate, not a tuned value.

Optional `--autocontrast` stretches each image before Tesseract reads it. On the Hindi 20 pages it moves Tesseract CER/WER from 0.426 / 0.608 to 0.416 / 0.602, a small gain. On 8 English pages it made no difference (0.184 vs 0.185), and Otsu binarisation made English much worse (0.308), so there is no binarisation option.

Fixes found while measuring: line output now keeps each engine's reading order (a global top-to-bottom sort interleaved the columns of two-column pages and inflated English CER from about 0.20 to 0.28), and `--lang auto` uses English-only Tesseract when a page has almost no Devanagari, because adding the Hindi model made English pages worse.

English evaluation pages: 18 English Wikisource pages. Scans are public domain except two pages (CC BY-SA 3.0); ground truth text is CC BY-SA 4.0 by Wikisource contributors. The data is not part of this repository. Only three pages were checked by eye, running headers are left out of the ground truth, and footnotes are appended, so some English error is reading order and not recognition.

## Skewed and badly lit scans

Whole-page scans are straightened (up to 15 degrees) and flattened for uneven lighting before Tesseract reads them. Clean pages pass through untouched. Use `--no-preprocess` to turn this off. Line boxes on a straightened page refer to the straightened image.

`python scripts/messy_eval.py` renders synthetic English pages and measures character error rate (CER) on four variants (4 pages each, Tesseract `eng`):

| Variant | Before | After |
| --- | --- | --- |
| clean | 0.000 | 0.000 |
| 8 degree skew | 0.992 | 0.000 |
| uneven lighting | 0.356 | 0.000 |
| skew + lighting | 0.975 | 0.000 |

These are synthetic pages with a clean font, so treat them as a regression check, not a real-world accuracy claim.

## Failures are loud

A page with no text, a failed OCR step, or a failed quality gate gets a `WARNING (indic-ocr)` line in `document.md`, a `warnings` list in its page JSON, a message on stderr, and the command exits with code 2.

## Storage and search

`indic-ocr store DB SOURCE OUTPUT_DIR` imports a run into SQLite (documents, per-run pages and lines, raw and normalised text, a needs-review flag). A re-run never overwrites an earlier run; the newest passing result is the selected one. `indic-ocr search DB "text"` runs a full-text search over the selected pages and `indic-ocr export DB out.jsonl` writes them out.

## Design inspiration

The per-page routing, cascade with fallback and resumable page-by-page processing follow patterns seen in other open-source projects, among them r-uben/socr (MIT), misbahsy/doc-router (MIT) and tensorlakeai/OpenIngest (Apache-2.0). No code was copied from them.

## Reproduce the Tesseract baseline

The vendor runs happened in Colab notebooks and are not part of this repository. The Tesseract baseline is reproducible with `scripts/baseline_tesseract.sh` on any host with Tesseract and the `hin` and `eng` traineddata.

```sh
python3.9 -m venv .venv39 && . .venv39/bin/activate
python -m pip install -e '.[test]'
tesseract --list-langs        # must list eng and hin
indic-ocr prepare-eval hindi-eval20.zip --mapping hindi20-mapping.json --out hindi20
scripts/baseline_tesseract.sh hindi20 baseline-out
cat baseline-out/eval.json | head
```

The script runs `indic-ocr run` on each page image, writes one prediction per page, and scores them with `indic-ocr eval`. Expect CER about 0.426 and WER about 0.608. The dataset ZIP and its mapping are not in this repository, see below. To score another engine, write one UTF-8 text file per page named `ID.txt` into a directory and run `indic-ocr eval hindi20 --predictions DIR`. Scoring rules are in [docs/scoring.md](docs/scoring.md).

## Routing and output

- **Tier 0** uses PDFium text rectangles and embedded raster image bounds for region-level triage. Each region records a usable, empty, or suspicious text layer. The legacy-font heuristic checks for known font names such as Kruti Dev combined with missing Devanagari letters, private-use characters, and a narrow set of punctuation and casing patterns. It can miss legacy mappings and flag genuine text. Image regions on mixed pages are OCR candidates. OCR lines mostly covered by accepted native text are suppressed. PDFs with no extracted text go through whole-page OCR.
- **Tier 1** runs Tesseract `hin+eng` and groups TSV word rows into lines. Missing Tesseract, `hin`, or `eng` produces a skip message on stderr and in JSON. The Python dependencies include no Tesseract binary or traineddata.
- **Tier 2** exposes the `VLMTier` interface with `StubVLM` as the default. Its skip also appears in provenance. A failed, empty, or gate-rejected escalation preserves the first available lines. Regions where every tier yields no lines have a null selection. Output may be incomplete even when the CLI successfully writes its reports.
- Each page records per-region attempts and their engine, tier, status, and gate checks. Every emitted line also has an engine and tier. Boxes are `[left, top, right, bottom]` in page-relative pixels with a top-left origin and exclusive right and bottom edges. PDF coordinates use the displayed page rotation and a nominal 300 DPI. Image pixel dimensions are retained after applying EXIF orientation. The reported image DPI is derived from approximately square metadata, rounded to an integer, or assumed to be 300 for OCR. A plugin can return a null box.
- Output uses simple top-to-bottom, left-to-right geometry. Cropped text rectangles can share boxes across lines. Image bounds can include illustrations, and mixed pages made from vector outlines can escape scan detection. Markdown is a text export with page boundaries. Raster OCR is capped at 24 million pixels per page and runs one region at a time.

## Memory acceptance

The observed peak was 301 MiB of sampled process-tree RSS including Tesseract,
with host swap enabled. The observer sampled Linux `/proc` about every 5 ms.
No cgroup peak was measured. Sampling can double-count shared resident pages
and miss short peaks between samples. The large-raster case was tested with
one page only. [Memory results and waiver](specs/001-pdf-routing-hindi-eval/acceptance-memory.md)

## Quality checks

The gate evaluates NFC text. Recorded offsets are zero-based Unicode code-point positions in that normalized text. Each check is available independently in the JSON.

| Check | Rule |
| --- | --- |
| Nonempty | Requires at least one non-whitespace character. |
| Orphaned matras | A dependent Devanagari vowel sign must follow a consonant, allowing an optional nukta and preceding vowel signs. |
| Stray viramas | Requires a preceding consonant, optionally with nukta. A virama can join to another consonant or terminate a syllable at a boundary. A directly following mark or independent Devanagari vowel is flagged, and a following ZWJ or ZWNJ must lead to a consonant. |
| Replacement characters | Flags every U+FFFD. |
| Script ratio | Measures Devanagari letters divided by letters across scripts. When a usable native region fails another check, its ratio provides a weak expectation for escalated candidates from that region. A deviation greater than 0.35 fails. Without an expectation or letters, the verdict is null. |

The gate measures structural plausibility. Correctly encoded wrong words, numbers, or omissions can pass. See [scoring rules](docs/scoring.md) for transcription-based evaluation.

## Hindi evaluation dataset

The 20-page evaluation ZIP is kept outside the repository and is excluded
from version control. Run `prepare-eval` with the ZIP and its local mapping
to write a dataset manifest with attribution to Merkel-Hilf and Peshcherova
(DOI `10.11588/data/EGOKEI`, CC BY 4.0). See the
[evaluation quickstart](specs/001-pdf-routing-hindi-eval/quickstart.md).

## Limits

- Tier 2 (PaddleOCR-VL 1.6) is wired in behind `--vlm paddleocr-vl` but needs a CUDA GPU and the `vlm` extra, so it is verified only on a Kaggle T4. It returns lines without boxes.
- The main scoreboard is 20 Hindi pages; the held-out check above adds 182 unseen pages from the same source. There is no mixed-script set and no handwriting.
- The structural quality gate checks plausibility, not correctness. Correctly encoded wrong words pass.
- Reading order is simple top-to-bottom, left-to-right. No table or multi-column layout.
- Memory was measured with host swap on. The swap-off run was skipped by decision (see Memory acceptance).
- The offline Python 3.9 install from a full source-build wheelhouse is unverified (task T001 is open).
- Tested on Python 3.9 on Oracle Linux 9 only.
- PyMuPDF (AGPL-3.0) and MinerU are deliberately not used.

## Licence

MIT, see [LICENSE](LICENSE). Copyright (c) 2026 Ajay Mathuriya. The project is still unpublished. `pyproject.toml` keeps the `Private :: Do Not Upload` classifier so it cannot be pushed to PyPI by accident, remove it when you decide to release.

The runtime and test dependencies are permissive (see the table below). The evaluation data is CC BY 4.0 and must keep its attribution to Merkel-Hilf and Peshcherova, DOI `10.11588/data/EGOKEI`. It is not part of this repository. Model weights keep their own licences: PaddleOCR-VL 1.6 is Apache-2.0, Arjuna-OCR is Apache-2.0 but its layout model is AGPL-3.0 and is not used, and TeleOCR has no licence file.

## Verified Python 3.9 environment and licences

| Component | Version | Licence | Source |
| --- | --- | --- | --- |
| CPython | 3.9.25 | PSF | [Python](https://www.python.org/) via Oracle Linux RPM |
| Pillow | 11.3.0 | MIT-CMU with bundled library notices | [Pillow](https://github.com/python-pillow/Pillow) |
| pypdfium2 | 5.15.2 | Apache-2.0 or BSD-3-Clause, with separate notices | [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) |
| PDFium | 159.0.8149.0 | BSD-3-Clause with bundled third-party notices | [PDFium](https://pdfium.googlesource.com/pdfium/) bundled in pypdfium2 |
| pytest | 8.4.2 | MIT | [pytest](https://github.com/pytest-dev/pytest) |
| ReportLab | 5.1.0 | BSD-3-Clause | [ReportLab](https://www.reportlab.com/) |
| Tesseract RPM | 4.1.1-11.el9_9 | Apache-2.0 | [Tesseract](https://github.com/tesseract-ocr/tesseract) |
| Tesseract `eng` and `hin` RPMs | 4.1.0-5.el9_6 | Apache-2.0 | [tessdata_fast](https://github.com/tesseract-ocr/tessdata_fast) |

The supplied venv includes ReportLab 5.1.0, whose import requires Python 3.10.
The tests generate PDFs with PDFium. The verified pytest dependencies are
exceptiongroup 1.3.2 (MIT), iniconfig 2.1.0 (MIT), packaging 26.3
(Apache-2.0 or BSD-2-Clause), pluggy 1.6.0 (MIT), Pygments 2.21.0
(BSD-2-Clause), tomli 2.5.0 (MIT), and typing_extensions 4.16.0 (PSF-2.0).

The pypdfium2 distribution keeps notices in
`pypdfium2-5.15.2.dist-info/licenses/`, including a separate CC BY 4.0
notice. Its `BUILD_LICENSES/` directory includes PDFium's notice and bundled
third-party notices for components such as FreeType, HarfBuzz, ICU,
libjpeg-turbo, and libpng. A Python 3.9 probe verified text rectangle extraction,
image bounds through two nested forms, and grayscale rendering. The project
wheel built locally with Hatchling 1.33.0 (MIT) on Python 3.12 and installed
offline on Python 3.9 with cached runtime and test wheels. A complete
Python 3.9 source-build wheelhouse still needs verification.

### Tesseract traineddata

Run the following from the repository root or set `TESSDATA_PREFIX` to a
writable local directory before running it. The engine and language pack
licences are in `/usr/share/licenses/tesseract/LICENSE` and
`/usr/share/licenses/tesseract-tessdata-doc/LICENSE` on Oracle Linux.

```sh
export TESSDATA_PREFIX="${TESSDATA_PREFIX:-$PWD/tessdata}"
mkdir -p "$TESSDATA_PREFIX"
cp /usr/share/tesseract/tessdata/eng.traineddata \
   /usr/share/tesseract/tessdata/hin.traineddata "$TESSDATA_PREFIX/"
tesseract --list-langs
```

| Staged file | SHA-256 |
| --- | --- |
| `eng.traineddata` | `7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2` |
| `hin.traineddata` | `4c73ffc59d497c186b19d1e90f5d721d678ea6b2e277b719bee4e2af12271825` |
