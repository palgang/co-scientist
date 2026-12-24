# Contract: API

Extends [003 contracts/api.md](../../003-gcp-team-workers/contracts/api.md).

## `POST /api/runs/{id}/resume`

Body, optional: `{"max_cost_usd": 10.0}`, the run's new total cost limit in USD. No body, `{}` and
`null` mean no new limit. Unknown keys are refused.

`202 RunMeta`, with the new `budget.max_cost_usd` and the raise in `budget_raises`. The audit entry
`run.resume` has `changes: {"max_cost_usd": [previous, new]}`.

| Refusal | When |
|---|---|
| `403 forbidden` | neither owner nor administrator |
| `409 not_resumable` | the run is not paused or stopped, or another request resumed it first |
| `409 cost_limit_not_raisable` | a new limit for a run that did not stop on its own cost limit; the message names what did |
| `422 cost_limit_required` | no new limit for a run that needs one |
| `422 invalid_cost_limit` | not finite, zero, negative, or not above both the limit and the amount used |
| `409 team_cap_reached`, `409 too_many_runs` | as before |

Every refusal leaves the run unchanged.

## `GET /api/runs/{id}`

Adds `cost_raise`: `{"used_usd", "limit_usd", "required"}` when a new limit can be given, else null.
`meta.budget_raises` lists the raises. `status.budget_raises` is the CLI's
`status --json` list: `[{at, previous_usd, new_usd, by}]`.
