# Implementation Plan: Raise the cost limit when resuming a run

**Branch**: `claude/project-thread-2o4gcb` | **Date**: 2026-12-24 | **Spec**: [spec.md](./spec.md)

## Summary

One new module, `budget_raise.py`, answers "may this run's cost limit be raised, must it be, and is
this amount valid?" for the API and the CLI. `POST /api/runs/{id}/resume` takes an optional
`max_cost_usd`; the change to the run's budget, the record of the raise and the return to `queued`
are one generation-checked write of `RunMeta`. The worker already applies `RunMeta.budget` at each
segment; it also copies the raises into the workspace. `run start --budget-cost` does the same
locally. The supervisor rewrites its closing feedback and overview when there are results newer
than the latest raise. Decisions are in [research.md](./research.md), records in
[data-model.md](./data-model.md), interfaces in [contracts/](./contracts/).

## Technical Context

**Language/Version**: Python 3.12; JavaScript ES2022 modules (UI, no build step)

**Primary Dependencies**: none new

**Storage**: a new record kind, `budget_raise`, in the existing `records` table (no SQL schema
change); one additive field in the hosted JSON record (`RunMeta.budget_raises`)

**Testing**: pytest with `FakeModelProvider` and stub servers; `node --test` for UI rendering

**Target Platform**: Cloud Run API and worker job; local CLI; current desktop browsers

**Project Type**: single Python package with a static web UI

**Performance Goals**: no extra object read when a run is opened; the run view already loads its workspace

**Constraints**: offline, deterministic tests; no model call from the API

**Scale/Scope**: one endpoint extended, one form, one CLI option, one shared module

## Constitution Check

| Principle | How the plan complies | Status |
|---|---|---|
| I. Scientist in the loop | Only an explicit entry by the scientist raises the limit. | Pass |
| II. Grounded and traceable | Raises are recorded; earlier overviews are kept. | Pass |
| III. Safety | Screening is untouched. | Pass |
| IV. Modularity | Agents and their contracts are unchanged. | Pass |
| V. Test-first | Unit, contract, supervisor, worker and render tests come first. | Pass |
| VI. Observable, budgeted | The same tracker enforces the new limit, from the spend already counted; there is still always a limit, and the team cap still applies. | Pass |
| VII. Simplicity | One module, one record; no new dependency or service. | Pass |
| Technical constraints | Additive: older records load, and the previous release ignores the new kind and field. | Pass |

Sensitive changes to flag in the PR: budget enforcement and persisted run state.

Post-design re-check: unchanged, Pass.

## Project Structure

```text
src/co_scientist/budget_raise.py        # NEW: the shared rule (offer, check)
src/co_scientist/models/run.py          # BudgetRaise record
src/co_scientist/supervisor/supervisor.py  # closing summaries after a raise
src/co_scientist/views.py               # raises in the status payload
src/co_scientist/cli.py                 # run start --budget-cost; raises in status
src/co_scientist/hosted/records.py      # RunMeta.budget_raises
src/co_scientist/hosted/api.py          # resume body; cost_raise on GET /api/runs/{id}
src/co_scientist/hosted/worker.py       # copies raises into the workspace
src/co_scientist/hosted/ui/*            # resume form, list of raises

tests/unit/test_budget_raise.py, test_hosted_records.py
tests/contract/test_hosted_resume_api.py, test_cli_budget_raise.py
tests/integration/test_budget_raise.py
tests/ui/js/*.test.mjs
```

**Structure Decision**: extend the existing package; the rule gets its own module because both
`cli.py` and `hosted/api.py` need it.

## Complexity Tracking

None.
