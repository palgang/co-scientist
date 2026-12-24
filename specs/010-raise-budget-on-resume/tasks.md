# Tasks: Raise the cost limit when resuming a run

**Input**: [spec.md](./spec.md), [plan.md](./plan.md), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/](./contracts/)

**Tests**: written first for each story (Principle V).

## Format: `[ID] [P?] [Story] Description`

## Phase 1: Setup

None: no new dependency or configuration.

## Phase 2: Foundational

- [x] T001 Unit tests for the rule in `tests/unit/test_budget_raise.py`: every case of FR-003 to FR-005, and the record's constraints
- [x] T002 Add `BudgetRaise` to `src/co_scientist/models/run.py`, with the constraints of data-model.md `BudgetRaise.previous_usd` and `BudgetRaise.new_usd`
- [x] T003 Implement `src/co_scientist/budget_raise.py` (FR-003, FR-004, FR-005, FR-013)
- [x] T004 Tests, then `RunMeta.budget_raises`, in `tests/unit/test_hosted_records.py` and `src/co_scientist/hosted/records.py` (FR-008, FR-014)

## Phase 3: US1 — Continue a run that ran out of money (P1)

- [x] T005 [US1] Supervisor tests in `tests/integration/test_budget_raise.py`: new work, nothing repeated, spend kept, within 5% of the new limit, closing summaries written again in the same iteration, kept when there is nothing new
- [x] T006 [US1] Closing summaries after a raise in `src/co_scientist/supervisor/supervisor.py` (FR-010, FR-011)
- [x] T007 [US1] Contract tests in `tests/contract/test_hosted_resume_api.py`: contracts/api.md, every refusal leaving the stored run unchanged, audit entry
- [x] T008 [US1] Resume body and `cost_raise` in `src/co_scientist/hosted/api.py` (FR-001 to FR-006)
- [x] T009 [US1] Worker test in `tests/integration/test_budget_raise.py`, then copying raises in `src/co_scientist/hosted/worker.py` (FR-007, FR-012)
- [x] T010 [US1] Client and render tests, then the resume form, in `tests/ui/js/` and `src/co_scientist/hosted/ui/`

**Checkpoint**: a stopped run can be continued from the web.

## Phase 4: US4 — Other resumes are unchanged (P1)

- [x] T011 [US4] Tests in `tests/contract/test_hosted_resume_api.py`: paused, stopped at the team's cap, and stopped on time resume without a limit and refuse one (FR-005)

## Phase 5: US2 — See who raised the limit (P2)

- [x] T012 [US2] Tests, then the raises in `src/co_scientist/views.py` and `src/co_scientist/hosted/ui/render.js` (FR-009)

## Phase 6: US3 — The same from the command line (P2)

- [x] T013 [US3] Tests in `tests/contract/test_cli_budget_raise.py`: contracts/cli.md
- [x] T014 [US3] `run start --budget-cost` and the raises in `status`, in `src/co_scientist/cli.py`

## Phase 7: Polish

- [x] T015 [P] Docs: `README.md`, and pointers from the 001, 003 and 004 contracts and data model
- [x] T016 Browser check of the resume form against a local API with fake data
- [x] T017 Full local sequence (`docs/development.md`)

## Dependencies

T001–T004 come first. US1 and US3 both need them and are otherwise independent. US4 tests what US1
builds. US2 needs the records of T002 and T004. MVP: Phases 2 to 4.
