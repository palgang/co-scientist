# Contract: showing source credibility and evidence strength

Applies to every surface that lists a hypothesis's sources or its reviews (FR-016).

## Source line

Labels: `peer-reviewed`, `preprint`, `web page`, `local document`, `type unknown`.
DOI check labels: `DOI verified`, `DOI title mismatch`, `DOI not found`; nothing for `not_checked`.
A retracted source adds `RETRACTED`.

| Surface | Format |
|---|---|
| `hypotheses show` | `  [src_…] Title https://… (peer-reviewed; DOI verified)`, `(preprint; RETRACTED)` |
| Markdown export, per hypothesis "Sources" list | `- [Title](url) (peer-reviewed; DOI verified)` |
| JSON export, `hypotheses show --json`, team API hypothesis detail | the record's `kind`, `retracted`, `doi`, `doi_check` fields |
| Web UI hypothesis page, "Sources" list | link, then a muted label `(preprint)`; retracted adds a `RETRACTED` badge |

Sources shown to a model: `[src_…] Title` / `Type: preprint` (plus `; RETRACTED`) / `URL: …` /
excerpt. Search tool results: each hit has `type` and `retracted`.

## Review line

For a review with `evidence_strength`:

| Surface | Format |
|---|---|
| `hypotheses show` | `  full / pass {…} evidence: moderate` |
| Markdown export | review line gains `evidence: moderate` |
| Web UI hypothesis page | review heading gains `· evidence: moderate` |

Reviews without it show nothing extra.
