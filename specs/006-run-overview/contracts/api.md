# Contract: research overview endpoint

Adds one row to [003 contracts/api.md](../../003-gcp-team-workers/contracts/api.md):

| Method and path | Who | Response |
|---|---|---|
| `GET /api/runs/{id}/overview` | any member | `{overview, feedback}`: the latest research overview and the latest per-iteration feedback, each a `MetaReview` record as in the JSON export, or `null` |

- Both are chosen from the meta-reviews the run's export would contain (FR-021): none written
  before a withholding, and no withheld hypothesis id in any direction.
- `overview` is the export's `overview`; `feedback` is the export's feedback with the highest
  `iteration` (ties: latest `created_at`).
- Before the run is planned: `{"overview": null, "feedback": null}`.
- `401`, `403` and `404` as for every run route.
