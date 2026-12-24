# Tasks: Runs Without Literature Search

**Input**: [spec.md](./spec.md), [plan.md](./plan.md), [contracts/cli.md](./contracts/cli.md)

**Tests**: written first for each story (Principle V).

## Format: `[ID] [P?] [Story] Description`

## Phase 1: US1 — Run without literature search (P1)

- [x] T001 [US1] Tests for `LiteratureSettings.off()` and `run plan --no-literature` (stored setting, agent table, workspace configuration unchanged) in `tests/contract/test_literature_off.py`
- [x] T002 [US1] Tests that each searching agent uses its search-off prompt with search off and its existing prompt with search on, that search-off reviews have no evidence strength, and that a whole search-off run makes no literature request and stores no source, in `tests/contract/test_literature_off.py`
- [x] T003 [US1] Implement `off()` in `src/co_scientist/models/run.py` and the option in `src/co_scientist/cli.py`
- [x] T004 [US1] Add the four `_off` prompts in `src/co_scientist/prompts/` and select them in `src/co_scientist/agents/`

## Phase 2: US2 — Blinded comparison of two runs (P2)

- [x] T005 [US2] Tests for pairing, cleaning, refusals and the key in `tests/unit/test_evaluation_materials.py`
- [x] T006 [US2] Implement `--pair` in `scripts/evaluation_materials.py`

## Phase 3: US3 — Automated comparison (P1)

- [x] T009 [US3] Tests for matching, the gap, the exact probability, readings, refusals, judging and the report in `tests/unit/test_compare_runs.py`
- [x] T010 [US3] Implement `scripts/compare_runs.py` and `src/co_scientist/prompts/run_overlap.md`

## Phase 4: Review follow-ups

- [x] T011 [US1] Test that a paused search-off run resumes with search off, in `tests/contract/test_literature_off.py`
- [x] T012 [US2] Say when a pair has fewer than `--top` ranks

## Phase 5: Polish

- [x] T007 [P] Docs: `README.md`, `docs/models.md`, `docs/evaluation.md`, and pointers in the 001 CLI contract and 007 spec
- [x] T008 Full local sequence (`docs/development.md`)

## Dependencies

T001, T002 → T003, T004; T005 → T006; T009 → T010; T007 and T008 last.
