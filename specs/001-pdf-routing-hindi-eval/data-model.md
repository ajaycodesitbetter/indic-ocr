# Data model — PDF routing and Hindi OCR evaluation

## PDF page and routing record

A PDF page has a one-based index, display dimensions, native text and region bounds. A readable page has one routing record. The record gives the route, reason, extraction status and any page-local error. State progresses from inspected to routed to extracted or failed. A native inspection error that leaves a renderable page selects OCR. An unreadable page is a page-numbered document error.

The route denotes the selected extraction path. A page on the OCR route can also carry usable native lines and their provenance. Existing line and region diagnostics remain available, including the skipped tier 2 attempt when escalation reaches the stub. Empty text with successful recognition is allowed on a blank page. Failed OCR can retain partial text with an explicit failure status.

## Evaluation dataset and prediction

The prepared dataset comprises a manifest, local attribution, and exactly 20 pairs of source images and line-joined UTF-8 references. Each pair has a unique stable ID, image path and reference path. The manifest records dataset title, creator or attribution parties, original source, licence and any required notices or preparation changes. Paths resolve within the dataset root. Reference basenames are unique, match the page IDs with a `.txt` suffix, and the text is nonempty after normalization.

A prediction is a UTF-8 file immediately inside the provided directory with the matching reference basename. A missing prediction contributes an empty hypothesis with `missing=true`. A present empty file contributes an empty hypothesis with `missing=false` and suspected truncation. Extra files are ignored. An unreadable or invalid matched file aborts scoring with its path in the error.

## Evaluation report

The report contains 20 rows sorted by ID, with reference character and word counts, edit counts, CER, WER, and both completeness flags. First strip U+200C and U+200D, then apply NFC, then collapse whitespace and trim. CER counts normalized Unicode code points including interior spaces. WER compares whitespace-delimited words. The suspected truncation flag is true for a present prediction when five times its normalized code-point count is less than four times the reference count. Rates are edits divided by reference counts. Overall rates use summed numerators and denominators. Insertions can produce rates greater than 1.
