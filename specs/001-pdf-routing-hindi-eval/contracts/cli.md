# CLI and output contract

## PDF processing

`indic-ocr run INPUT --out OUTPUT` retains its existing input forms and output files. For PDF inputs, every readable page contributes an ordered Markdown section and a UTF-8 JSON file named `page-NNNN.json`. Each PDF JSON result adds a `routing` object with these fields.

| Field | Contract |
| --- | --- |
| `route` | `native` or `ocr` |
| `reason` | One of `usable_native`, `no_native_text`, `unusable_native_text`, `incomplete_native_text`, `native_inspection_failed` |
| `status` | `completed` or `failed` |
| `error` | Null on completion, otherwise a human-readable error identifying the failed step |

Use the existing top-level one-based `page` field with the routing record. Continue processing after a routable page's OCR failure and report that failure with its page number in JSON and on stderr. Exit zero when output is written for every readable page in an otherwise valid run, including runs with page-local OCR failures. A fatal input or output error exits nonzero. Existing image output behavior and JSONL evaluation remain available.

## Corpus preparation

`indic-ocr prepare-eval ARCHIVE.zip --mapping MAPPING.json --out DATASET_DIR` consumes a local ZIP and a UTF-8 JSON object with an `attribution` object and a `pages` array. Attribution requires nonempty string fields `title` and `source`, a nonempty `creators` array of names and a `license` string equal to `CC-BY-4.0`. Supply string fields `notices` and `changes` where applicable. The operator reviews the source and terms before preparation. Each page entry has `id`, `image_member` and `reference_member` pointing to unique ZIP entries. IDs are portable file stems containing ASCII letters, digits, underscores or hyphens. Preserve case and reject filename collisions, including case-insensitive collisions.

Validate all mapped members, reject unsafe paths, symlinks, duplicates and corrupt or non-image entries, and copy only mapped regular members with bounded extraction. Keep the original reference lines in UTF-8. Publish to a fresh output directory only on success. Write `manifest.json` with the attribution and a `pages` array containing `id`, `image` and `reference` relative paths. Place references at `references/ID.txt` and images at `images/ID.EXT`.

## Directory scoring

`indic-ocr eval DATASET_DIR --predictions PREDICTIONS_DIR` validates the prepared dataset and prints one JSON object to stdout. Inputs must be local. The report has `pages`, `cer`, `wer` and `per_page`. Each row has `id`, `cer`, `wer`, `character_edits`, `word_edits`, `reference_characters`, `reference_words`, `missing` and `suspected_truncation`. Rates are fractions. See the [data model](../data-model.md) for formulas and flag semantics.

Invalid dataset, missing predictions directory or unreadable matched file exits nonzero, with a path or page ID and actionable cause on stderr. Emit no successful report for invalid inputs. `indic-ocr eval MANIFEST.jsonl` continues to use the existing JSONL schema and metrics.
