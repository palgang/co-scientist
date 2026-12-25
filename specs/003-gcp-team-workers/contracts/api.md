# Contract: Hosted HTTP API

Base path `/api`. JSON in and out. Every request must carry IAP's signed identity header; without
a valid one the response is `401` (FR-B10). Errors are `{"error": "<code>", "message": "…"}`.
Record shapes mirror [data-model.md](../data-model.md) and the CLI's JSON output
([001 contracts/cli.md](../../001-hypothesis-engine/contracts/cli.md)).

| Method and path | Who | Result |
|---|---|---|
| `GET /api/me` | any member | `{email, role: "member"\|"admin"}` |
| `GET /api/settings` | any member | `TeamSettings` plus `month_spend` (`cost_usd`, `unpriced_calls`) |
| `PUT /api/settings` | admin | updated `TeamSettings`; audited |
| `GET /api/runs` | any member | `[RunMeta]`, newest first, without deleted runs |
| `POST /api/runs` | any member | `201 RunMeta` (`queued`) and a worker starts. Body: `{goal, constraints[], preferences[], seed_hypotheses[], budget?}`. `409 team_cap_reached` with the cap and spend; `409 too_many_runs` above `max_concurrent_runs` |
| `GET /api/runs/{id}` | any member | `{meta, status}`; `status` is the CLI's `status --json` for the run (project identifiers and URLs hidden in its status message and `task_failures`), or null before planning |
| `GET /api/runs/{id}/hypotheses` | any member | ranked list as `hypotheses list --json`; `?all=true` includes rejected (never withheld) |
| `GET /api/runs/{id}/hypotheses/{hid}` | any member | `hypotheses show --json`: text, reviews, matches, Elo history, cluster, lineage, sources, provenance |
| `GET /api/runs/{id}/tournament` | any member | `{matches[], elo_history{hid: [[at, elo]]}, clusters[]}` without withheld hypotheses |
| `GET /api/runs/{id}/sources` | any member | `[{id, title, url}]`: every source retrieved during the run, oldest first; `[]` before planning ([005](../../005-readable-references/contracts/api.md)) |
| `GET /api/runs/{id}/overview` | any member | `{overview, feedback}`: latest research overview and latest feedback, as the export shows them (added by [006](../../006-run-overview/contracts/api.md)) |
| `GET /api/runs/{id}/export?format=md\|json` | any member | the CLI export as a download |
| `POST /api/runs/{id}/steer` | owner or admin | `202 SteeringRequest`. Body `{action, payload}` with `action` in `add_hypothesis`, `add_review`, `mark` |
| `POST /api/runs/{id}/pause` | owner or admin | `202`; the run pauses after in-flight tasks |
| `POST /api/runs/{id}/resume` | owner or admin | `202`; a worker continues the run (refused at the cap). Optional body `{max_cost_usd}` for a run that stopped on its cost limit ([010](../../010-raise-budget-on-resume/contracts/api.md)) |
| `DELETE /api/runs/{id}` | owner or admin | `204`; the worker stops at the next task boundary; data removed; audited |

[009](../../009-per-run-agent-models/contracts/api.md) adds `GET /api/models`, `GET` and
`PUT /api/admin/models`, and `models` on `POST /api/runs`.

Status codes: `401` no or invalid identity, `403` signed in but not allowed (not on the team list
or not owner/admin), `404` unknown or deleted run, `409` state conflict (cap, concurrency, run
not steerable), `422` invalid body.

The API never runs the safety screen or a model itself: every model call happens in the worker,
behind the safety screen (FR-B05).
