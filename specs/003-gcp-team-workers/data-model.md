# Data Model: Team Deployment on GCP

Hosted records are JSON objects in the deployment's Cloud Storage bucket. Each run's research
records (goal, hypotheses, reviews, matches, model calls, …) stay in its own SQLite workspace with
the unchanged v1 schema of [the hypothesis engine](../001-hypothesis-engine/data-model.md), stored
as a snapshot object. Every hosted object carries `schema: 1`; a reader refuses a newer version.

## Bucket layout

| Object | Written by | Record |
|---|---|---|
| `team/settings.json` | API (administrators) | `TeamSettings` |
| `team/audit/<ulid>.json` | API | `AuditEntry` |
| `runs/<id>/meta.json` | API and worker (conditional writes) | `RunMeta` |
| `runs/<id>/workspace.db` | worker holding the lease | SQLite snapshot (schema v1) |
| `runs/<id>/lease.json` | worker | `Lease` |
| `runs/<id>/inbox/<ulid>.json` | API | `SteeringRequest` |
| `runs/<id>/spend/<YYYY-MM>.json` | worker | `MonthSpend` |

## TeamSettings

| Field | Type | Default |
|---|---|---|
| `admins` | list of e-mail addresses | the deployer |
| `default_budget` | `Budget` (001) | 5 USD, 8 h, 3 iterations |
| `monthly_cap_usd` | float > 0 | 20.0 |
| `max_concurrent_runs` | int ≥ 1 | 3 |
| `segment_seconds` | int | 14 400 (4 h soft deadline per worker execution) |
| `max_consecutive_failures` | int | 3 |

## AuditEntry

`at`, `actor` (e-mail), `action` (`settings.update`, `run.delete`, …), `target`, `changes`.

## RunMeta

| Field | Type | Notes |
|---|---|---|
| `id` | `hr_<ulid>` | hosted run id, used in URLs |
| `owner` | e-mail | from the verified IAP identity |
| `created_at`, `updated_at` | datetime | |
| `goal` | text, constraints, preferences, seed hypotheses | as submitted |
| `title` | str | first line of the goal |
| `budget` | `Budget` | member's or the default; `budget_source` = `member` \| `default` |
| `state` | `HostedState` | see below |
| `run_id` | str \| None | the workspace `Run` id once planned |
| `status_message` | str | last human-readable status |
| `segments` | int | worker executions so far |
| `consecutive_failures` | int | reset by a segment that makes progress |
| `spend_usd`, `unpriced_calls`, `tokens` | numbers | copied from the latest snapshot |

`HostedState`: `queued` → `running` ⇄ `between_segments` → `completed` \| `stopped` \| `paused`
\| `refused` \| `failed`; any → `deleted`. `paused` and `stopped` resume to `queued`.
`RunMeta.budget_raises` is added by [010](../010-raise-budget-on-resume/data-model.md).

## Lease

`holder` (worker execution name), `expires_at`. Taken and renewed with `ifGenerationMatch`.

## SteeringRequest

`id`, `run_id`, `actor`, `at`, `action` (`add_hypothesis`, `add_review`, `mark`, `pause`,
`resume`), `payload` (the same fields as the CLI command). The worker records the outcome in the
workspace as it does for CLI steering, and copies the request with its `outcome` to
`runs/<id>/steering/<request id>.json`; the inbox object is deleted once applied. A request is
applied at most once: that copy is written with outcome `pending` before the request is applied,
so a retry after a store error does not apply it again. A `pending` copy left by a worker that
stopped is reported as "outcome unknown" rather than applied a second time.

## MonthSpend

`month` (`YYYY-MM`), `cost_usd`, `unpriced_calls`, `tokens` for one run in one month.
