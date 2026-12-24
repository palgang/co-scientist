# Data model: Raise the cost limit when resuming a run

## BudgetRaise (workspace record, kind `budget_raise`)

| Field | Type | Rule |
|---|---|---|
| `id` | str, prefix `brs` | the same id in the workspace and in `RunMeta` |
| `created_at` | datetime | when the raise was made |
| `run_id` | str | the workspace run |
| `previous_usd` | float | above 0 |
| `new_usd` | float | finite, above `previous_usd` |
| `by` | str | the member's email, or `scientist` from the local CLI |

Never changed after it is written.

## RunMeta (hosted record, `runs/{id}/meta.json`)

| Field | Type | Meaning |
|---|---|---|
| `budget_raises` | list of BudgetRaise, default `[]` | every raise, oldest first |

`RunMeta.budget.max_cost_usd` is the limit in effect: always the last raise's `new_usd`, if any. The
raise, the limit and the state `queued` are written together. The worker copies raises it does not
find in the workspace before the supervisor runs.

## CostRaiseOffer (response only)

| Field | Type | Meaning |
|---|---|---|
| `used_usd` | float | cost counted so far |
| `limit_usd` | float | the run's own current limit |
| `required` | bool | false when a token limit may be what stopped the run |

## State

`stopped → running` (or `queued`) after a stop on the run's own cost limit needs a raise. The local
raise clears `stop_reason` in the same transaction, so if the process ends before the run starts, a
plain `run start` continues it. All other transitions are unchanged.
