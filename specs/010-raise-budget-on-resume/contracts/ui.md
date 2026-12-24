# Contract: Run view

Extends [004 contracts/ui.md](../../004-web-ui/contracts/ui.md).

- When `cost_raise` is not null and the member may resume, **Resume** opens a form instead of
  resuming at once. It shows the amount used and the current limit, and a field "New cost limit
  (USD)" that says it is the new total, not an amount to add, and that the team's monthly cap still
  applies. The field is required when `cost_raise.required`; otherwise leaving it empty resumes with
  the current limit.
- A refused entry shows the API's message, and the form stays open with what was typed.
- In every other resumable state the plain **Resume** button is unchanged.
- "Goal, budget and models" shows the limit in effect, and one line per raise: previous limit, new
  limit, who and when.
