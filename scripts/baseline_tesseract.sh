#!/bin/sh
# Run the Tesseract hin+eng tier on every page image of a prepared eval dataset and score it.
# Usage: scripts/baseline_tesseract.sh DATASET_DIR OUT_DIR
# DATASET_DIR comes from `indic-ocr prepare-eval`. Requires tesseract with hin and eng.
set -eu
[ $# -eq 2 ] || { echo "usage: $0 DATASET_DIR OUT_DIR" >&2; exit 2; }
D=$1; B=$2
[ -d "$D/images" ] || { echo "no images dir in $D" >&2; exit 2; }
[ ! -e "$B" ] || { echo "$B already exists; use a fresh directory" >&2; exit 2; }
mkdir -p "$B/preds" "$B/raw"
for img in "$D"/images/*; do
  id=$(basename "$img"); id=${id%.*}
  indic-ocr run "$img" --out "$B/raw/$id" > "$B/raw/$id.log" 2> "$B/raw/$id.err"
  sed '/^## Page/d' "$B/raw/$id/document.md" | sed '/^$/N;/^\n$/D' > "$B/preds/$id.txt"
done
indic-ocr eval "$D" --predictions "$B/preds" > "$B/eval.json"
python3 -c 'import json,sys; r=json.load(open(sys.argv[1])); print("pages=%d CER=%.3f WER=%.3f" % (r["pages"], r["cer"], r["wer"]))' "$B/eval.json"
