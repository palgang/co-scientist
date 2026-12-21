# Data Model: Research Overview on the Run Page

No new records and no schema change. The feature reads the existing `MetaReview` record
(`src/co_scientist/models/tournament.py`):

| Field | Use |
|---|---|
| `kind` | `"overview"` or `"feedback"` |
| `iteration` | shown with feedback; orders feedback (R3) |
| `content` | the text shown |
| `directions[]` | overview only: `title`, `summary`, `hypothesis_ids[]`, `next_experiments[]` |
| `created_at` | the withholding filter and tie-breaking |

Filtering (FR-005), as the export applies it: a meta-review created before the latest
withholding (a withheld hypothesis's `updated_at`, or an unsafe review's `created_at`) is dropped
whole; withheld ids are removed from every direction's `hypothesis_ids`.
