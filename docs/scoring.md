# Scoring

Run `indic-ocr eval pages.jsonl` on UTF-8 JSON Lines with one record per page in the evaluated set. Blank lines in the manifest are ignored. Each record requires a string `reference` and a string or null `hypothesis`. Use the page JSON `text` as the hypothesis. Use null when the system fails to produce output, and an empty string for a completed empty transcription. Both incur deletion errors against a nonempty reference. Null hypotheses additionally increment the failure count. Use the same reference pages and reading order for every system comparison.

```json
{"reference":"क्षेत्र में काम", "hypothesis":"क्षेत्र मे काम"}
```

## Normalization and metrics

Remove U+200D ZWJ, normalize to NFC, then collapse any whitespace run to one ASCII space and trim the ends. Preserve U+200C ZWNJ, case, punctuation, digits, vowel marks, anusvara, chandrabindu, and replacement characters. This keeps `।` distinct from `|`, `१` distinct from `1`, and `ं` distinct from `ँ`.

- **CER** uses Unicode code points, including normalized spaces.
- **WER** splits by normalized spaces. Punctuation remains in its word.
- **Akshara-cluster CER** uses the project-specific tokens below, including normalized spaces.

All three metrics use Levenshtein distance with unit insertion, deletion and substitution costs. Compute edit counts per page, sum them and divide by the total number of reference tokens for that metric. Page-level distances preserve page boundaries. Insertions on empty references count toward the numerator. Rates can exceed one. A corpus with zero reference tokens for a metric reports a null rate and still reports edits. The harness ships without an evaluation corpus.

## Akshara tokens

Start a token at each base code point and attach following Unicode marks. A Devanagari consonant followed by virama and another Devanagari consonant stays in the same token, even across multiple conjunct links. A preserved ZWNJ immediately after such a virama attaches to the current token and ends it. Leading marks without a base are individual tokens. Outside the conjunct rule, letters of other scripts, punctuation, digits, and whitespace are separate code-point tokens, with adjacent marks attaching to a preceding non-space base. This is a scoring convention for modern Hindi and mixed text.

| Case | Input | Tokens after normalization |
| --- | --- | --- |
| Conjunct | `क्षा` (KA + VIRAMA + SSA + AA sign) | `[क्षा]` |
| Nukta | `क़` (U+0958) or `क़` (KA + NUKTA) | `[क़]` in either case |
| ZWJ | KA + VIRAMA + ZWJ + SSA vs. KA + VIRAMA + SSA | `[क्ष]` in either case |
| ZWNJ | KA + VIRAMA + ZWNJ + SSA | `[KA + VIRAMA + ZWNJ, SSA]` |
| Mixed | `का A1` | `[का, SPACE, A, 1]` |

With reference `क्ष` and hypothesis `क`, CER counts two deletions over three reference code points. Akshara-cluster CER counts one substitution over one reference token. Each equivalent nukta or ZWJ pair above counts zero edits.
