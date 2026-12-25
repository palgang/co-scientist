# Contract: UI views

Views are addressed by the URL hash so a reload (and sign-in after expiry) returns to the same view.
Every API call goes to workstream B's API ([003 contracts/api.md](../../003-gcp-team-workers/contracts/api.md)).

| View | Hash | API calls | Shows | Controls |
|---|---|---|---|---|
| Runs | `#/` | `GET /api/me`, `GET /api/runs`, `GET /api/settings` | each run's title, owner, state, status message, spend; the month's team spend against the cap | "New run" |
| New run | `#/new` | `GET /api/settings` (default budget), `POST /api/runs` | form: goal, constraints, preferences, seed ideas (one per line), budget (cost, hours, iterations; default prefilled) | submit; a `409` (cap, concurrency) or `422` is shown with its message |
| Run | `#/runs/{id}` | `GET /api/runs/{id}` every 3 s while active, `GET /api/runs/{id}/hypotheses`, `GET /api/runs/{id}/sources` | state and status message (refusal reasons verbatim), budget used/left, tasks by agent, why tasks failed (when any did), leaderboard, model calls and non-EU processing, withheld count | owner/admin only: pause, resume, delete, add hypothesis, mark, review (on the hypothesis); export MD/JSON for everyone |
| Hypothesis | `#/runs/{id}/h/{hid}` | `GET /api/runs/{id}/hypotheses/{hid}`, `GET /api/runs/{id}/tournament`, `GET /api/runs/{id}/sources` | unverified label, summary, rationale, experiment, reviews, matches with outcome and debate, rating history (chart and table), cluster, lineage (parents, links), sources (links), provenance (agent, method, model, prompt version, location, non-EU flag) | owner/admin only: mark preferred/rejected, add review |
| Tournament | `#/runs/{id}/tournament` | `GET /api/runs/{id}/tournament`, `GET /api/runs/{id}/hypotheses`, `GET /api/runs/{id}/sources` | leaderboard, rating history per hypothesis, matches (participants, format, winner, debate), clusters as research directions | none |

The run view's "Research overview" section, and its extra `GET /api/runs/{id}/overview` call, are
specified in [specs/006 contracts/ui.md](../../006-run-overview/contracts/ui.md).

The new-run form's "Models" section, the models on the run view and the administrators' "Allowed
models" screen are specified in
[specs/009 contracts/ui.md](../../009-per-run-agent-models/contracts/ui.md).

Resuming a run that stopped on its cost limit is specified in
[specs/010 contracts/ui.md](../../010-raise-budget-on-resume/contracts/ui.md).

Rules:

- Controls the API would refuse are not offered: steering, pause, resume and delete appear only for
  the run's owner or an administrator (`/api/me` role and the run's `owner`), and only in states the
  API accepts (pause while queued/running/between segments; resume while paused/stopped; steering
  unless completed, refused, failed or deleted).
- A refused request still shows the API's `message` (for example when another member changed state).
- Every hypothesis shown carries "Unverified hypothesis" unless the CLI would show otherwise.
- `401` or an IAP redirect: "Your session expired" with a link that reloads the view.
- `404` on a run: "This run no longer exists" (deleted meanwhile).
- Lists over 50 rows are paginated.
- A background refresh that fails transiently (network, an unreadable answer, timeout, rate limit,
  server error) keeps the view on screen, says so in the live region and tries again. The message
  goes away when a refresh succeeds. Healthy refreshes stay 3 s apart (SC-C03); after each failure
  in a row the wait doubles, up to 60 s, and the first success returns it to 3 s.
- A permanent refusal (expired session, lost access, deleted run) replaces the view with its
  message. So does an error in the page itself: repeating the request would not fix it, so it is
  not retried.
- While a form is being edited, such an error is shown directly above that form instead, the typed
  text stays, and background refreshes stop.
- Returning to the tab refreshes a run view at once, except when the run shown is completed,
  refused, failed or deleted. Paused and stopped runs are refreshed, since another member may have
  resumed them.
- A refused request's message stays across background refreshes until the member dismisses it, acts
  again or opens another view: it does not disappear by itself, so it cannot be missed. Dismissing
  it keeps the typed text. It is drawn only on the view the request was sent from; if the member
  has moved on by the time the answer arrives, the outcome is given in the live region and the view
  they are reading is left alone.
- `index.html` has no inline script, style or event handler: the content security policy blocks
  them without a visible error.
- A form or control sends one request at a time: a second submit while the first runs is ignored.
- A malformed link opens its view with the text as given; the API then answers "not found".
- Source and hypothesis ids inside record text are shown as titles and research directions by name, never
  as ids ([005 contracts/api.md](../../005-readable-references/contracts/api.md)).
