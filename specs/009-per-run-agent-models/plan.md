# Implementation Plan: Per-run, per-agent model selection

**Branch**: `claude/project-thread-0l89ah` | **Date**: 2026-12-24 | **Spec**: [spec.md](./spec.md)

## Summary

One new module, `model_choice.py`, answers "may this run use these models?" for the web API and
the CLI: assignable agents, eligible Gemini profiles, the allow-list, capability problems (from the
existing `plan_agents`) and the region policy. An administrator edits the allow-list, a new key of
`TeamSettings`, on a new screen. `POST /api/runs` takes an optional `models` map, checks it, and
stores the choice and the defaults in effect in `RunMeta`. The worker applies them when it plans
the run; from then on the run's own configuration snapshot decides, including the profile
definitions. The safety agent is never assignable. Decisions are in [research.md](./research.md),
records in [data-model.md](./data-model.md), interfaces in [contracts/](./contracts/).

## Technical Context

**Language/Version**: Python 3.12; JavaScript ES2022 modules (UI, no build step)

**Primary Dependencies**: none new

**Storage**: two additive fields in the hosted JSON records (`TeamSettings.allowed_models`,
`RunMeta.models`); no SQLite schema change

**Testing**: pytest with `FakeModelProvider`; `node --test` for UI rendering

**Target Platform**: Cloud Run API and worker job; local CLI; current desktop browsers

**Project Type**: single Python package with a static web UI

**Performance Goals**: at most two more small object reads when starting a run or opening the form

**Constraints**: offline, deterministic tests; no model call from the API; no secret, project id or
endpoint in a browser-facing response

**Scale/Scope**: three endpoints, one screen, one form section, one shared module

## Constitution Check

| Principle | How the plan complies | Status |
|---|---|---|
| I. Scientist in the loop | The scientist gains a choice; nothing is decided for them. | Pass |
| II. Grounded and traceable | The run records what was chosen and the defaults in effect; provenance still records the model actually used. | Pass |
| III. Safety | The safety agent is refused in every entry point, and `--default-model` no longer changes it. Strengthens the screen; adds no flag. | Pass |
| IV. Modularity | Uses the existing provider interface and capability planning; agents are unchanged. | Pass |
| V. Test-first | Unit, contract, worker and render tests are written and seen failing first. | Pass |
| VI. Observable, budgeted | Pricing follows the chosen profile through the existing path; unknown prices stay counted as unknown. | Pass |
| VII. Simplicity | One module, no new dependency or service. | Pass |
| Technical constraints | Additive record fields with defaults: older records load unchanged. | Pass |

Sensitive changes to flag in the PR: persisted run record, new API surface, new admin setting,
safety screening (tightened), and the CLI refusing `--model safety=...`.

Post-design re-check: unchanged, Pass.

## Project Structure

```text
src/co_scientist/model_choice.py        # NEW: shared rules (assignable, eligible, check, apply)
src/co_scientist/config.py              # apply_overrides: refuses safety, pins it under --default-model
src/co_scientist/cli.py                 # run plan: shared check, deployment allow-list
src/co_scientist/export.py              # to_json: optional redaction of profile connection details
src/co_scientist/hosted/records.py      # TeamSettings.allowed_models, RunModels, RunMeta.models
src/co_scientist/hosted/team.py         # set_allowed_models (generation-checked)
src/co_scientist/hosted/api.py          # GET /api/models, GET|PUT /api/admin/models, models on POST /api/runs
src/co_scientist/hosted/redact.py       # NEW: hides project ids and URLs in status text
src/co_scientist/hosted/runtime.py      # gives the API the deployment's configuration
src/co_scientist/hosted/worker.py       # applies the recorded choice; keeps the run's own profiles
src/co_scientist/hosted/ui/*            # Models section, assignment on the run page, admin screen

tests/unit/test_model_choice.py, test_config.py, test_hosted_records.py, test_hosted_runtime.py
tests/contract/test_hosted_models_api.py, test_cli_models.py
tests/integration/test_hosted_run_models.py
tests/ui/js/*.test.mjs
```

**Structure Decision**: extend the existing package; the shared rules get their own module because
both `cli.py` and `hosted/` need them.

## Complexity Tracking

None.
