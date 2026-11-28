# Quickstart — Offline acceptance on Python 3.9

Run these steps after implementation on Linux with networking disabled. Use a machine or VM with 945 MB RAM and swap disabled for CPU acceptance. Stage a compatible local wheelhouse with the project wheel and its runtime and test dependencies. Stage Tesseract and licensed `hin` and `eng` traineddata, the agreed PDF fixtures, and the separately supplied ZIP and attribution mapping described in the [CLI contract](contracts/cli.md). For a private `TESSDATA_PREFIX`, place the traineddata files directly in that directory and copy the packaged Tesseract TSV configuration to `$TESSDATA_PREFIX/configs/tsv`. The commands assume fresh output paths and staged assets under `$FIXTURES`, including the bilingual PNG containing `भारत` and `scanned test`.

```sh
python3.9 -m venv .venv39
. .venv39/bin/activate
python -m pip install --disable-pip-version-check --no-index --find-links "$WHEELHOUSE" 'indic-ocr[test]'
python --version
tesseract --list-langs
INDIC_OCR_BILINGUAL_FIXTURE="$FIXTURES/bilingual.png" \
  python -m pytest -q tests/test_ocr.py tests/test_eval.py
```

During implementation, run the new regression cases against the starting code first and record their expected failures. After implementation the full suite should pass and Tesseract should list both languages.

## PDF routing

```sh
indic-ocr run "$FIXTURES/native.pdf" --out acceptance/native
indic-ocr run "$FIXTURES/scan.pdf" --out acceptance/scan
indic-ocr run "$FIXTURES/mixed.pdf" --out acceptance/mixed
```

Expect native, OCR, and native/OCR/OCR respectively. The mixed fixture has usable native text, a scanned body with a selectable page number, and garbled native text. Inspect one indexed route and reason per page and verify page order in Markdown. Check both agreed Hindi and English words in the scan output. Run the blank page and injected OCR failure tests. A successful blank result can be empty. The failed OCR page retains its route, and subsequent readable pages still appear.

On the constrained host, repeat mixed and scanned processing with a multipage input and a large-page raster case. Record available RAM, swap status and the peak for the complete process tree using the host's process-group or cgroup measurement. Verify the run completes within the machine budget and confirm from the tests that page OCR and engine invocations are serial. Tier 2 remains a model-free skip when reached.

## Evaluation

```sh
indic-ocr prepare-eval "$FIXTURES/hindi20.zip" \
  --mapping "$FIXTURES/hindi20-mapping.json" --out acceptance/hindi20
cp -R acceptance/hindi20/references acceptance/predictions-exact
indic-ocr eval acceptance/hindi20 --predictions acceptance/predictions-exact
cp -R acceptance/predictions-exact acceptance/predictions-edge
```

Confirm attribution and all 20 pairs in the prepared manifest. The exact report has 20 rows with zero CER and WER and both flags clear. In the edge copy, remove one prediction, empty a different file and shorten a third to half its normalized character length. Add an unrelated text file and rerun.

```sh
indic-ocr eval acceptance/hindi20 --predictions acceptance/predictions-edge
```

Expect 20 rows. The missing file scores 1 for each rate with only the missing flag set. Both present shortened outputs have the truncation flag set, and the extra file has no effect. In a fresh exact copy, insert one character inside a reference word and rescore. Expect one character and one word edit, with each overall rate equal to one divided by its corpus reference count. Validate actionable errors for an absent predictions directory, an invalid UTF-8 matched file and an incomplete or invalid dataset. See the [data model](data-model.md) for the normalization order and length rule.

## Phase 5 offline acceptance results

The acceptance run used Oracle Linux 9.8 x86-64 and a fresh CPython 3.9.25 virtual environment. The sandbox exposed only a down loopback interface and no routes to other hosts. The current checkout was built into a wheel offline using Python 3.12 and cached build dependencies, then installed on Python 3.9 using local wheels only. The installed runtime and test versions were pypdfium2 5.15.2, Pillow 11.3.0 and pytest 8.4.2. Tesseract 4.1.1 used the local `hin` and `eng` language files recorded in the README.

- The full suite passed with **77 passed in 8.42 s**, including real bilingual OCR. The initial run passed 76 tests and failed the bilingual smoke because the private traineddata directory lacked `configs/tsv`. Adding the packaged configuration restored TSV output without an application change.
- The installed CLI returned native, OCR, and native/OCR/OCR for the native, scanned, and mixed PDFs. Numbered JSON and Markdown followed the original page order. All pages completed with a routing reason, and OCR recovered `भारत` and `scanned test` from the scan and the mixed PDF's scanned body.
- The installed CLI prepared all 20 supplied pairs, preserving image and reference bytes and recording the supplied CC BY 4.0 attribution to Merkel-Hilf and Peshcherova, DOI `10.11588/data/EGOKEI`. Exact predictions yielded zero CER and WER. The missing, empty, and half-length cases had the expected flags across 20 rows, and an extra file left the result unchanged. The single within-word insertion yielded CER `1/14149` and WER `1/2520`. Absent predictions, invalid matched UTF-8 and an invalid dataset each produced a nonzero exit and a diagnostic.

A complete Python 3.9 source-build wheelhouse still needs verification. The swap-disabled OCR acceptance also remains outstanding. [Memory acceptance results](acceptance-memory.md)
