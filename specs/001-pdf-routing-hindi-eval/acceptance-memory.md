# OCR memory acceptance

**T019 is done with waiver.** The OCR cases passed with host swap enabled. The owner intentionally **SKIPPED** the swap-disabled acceptance run because the sampled process-tree RSS peak (301 MiB including Tesseract) was well within RAM on the 945 MB target host and disabling host swap risks a hang. No system change was made.

Oracle Linux 9.8 x86-64 reported 968,600 KiB of RAM (945.9 MiB) and 3,064,824 KiB of configured swap across two files. Both swap files were in use. The sandbox exposed only a down loopback interface and no routes to other hosts. The installed CLI ran under CPython 3.9.25 with Tesseract 4.1.1 and the staged `hin` and `eng` data. [Offline environment and suite results](quickstart.md#phase-5-offline-acceptance-results)

| Input | Pages | Observed peak tree RSS (KiB) | Observed peak tree swap (KiB) | Maximum simultaneous Tesseract processes observed |
| --- | ---: | ---: | ---: | ---: |
| Native PDF | 1 | 31,000 | 0 | 0 |
| Scanned bilingual PDF | 1 | 71,232 | 0 | 1 |
| Mixed PDF | 3 | 72,848 | 0 | 1 |
| Repeated bilingual scan | 6 | 74,320 | 0 | 1 |
| Large scanned PDF | 1 | 308,020 | 0 | 1 |
| Blank PDF | 1 | 61,544 | 0 | 1 |

Each installed CLI invocation ran to completion before the next began. A separate observer sampled Linux `/proc` about every 5 ms and summed `VmRSS` and `VmSwap` for the CLI and its recursive descendants, including the Tesseract subprocesses. No cgroup peak was measured. This method can double-count shared resident pages and miss short peaks between samples. Zero observed process-tree swap describes these samples while host swap was active.

The mixed PDF completed in native/OCR/OCR order. All six repeated scan pages completed in order and contained the expected Hindi and English text. The large-raster case was tested with one page only. The 4,000 × 2,000 point input rendered at 6,928 × 3,464 pixels, below the 24 million pixel cap, and OCR recovered both sample phrases. The blank page exercised the model-free tier 2 skip and recorded `VLM tier is a stub` in JSON and on stderr. The full suite also verified that the previous PDF page was closed before opening the next and that the bilingual pass ran before English refinement with a one-thread limit.
