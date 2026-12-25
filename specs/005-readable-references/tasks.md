# Tasks: Readable Research Directions and Source References

**Input**: [spec.md](./spec.md), [plan.md](./plan.md), [contracts/api.md](./contracts/api.md)

**Tests**: written first for each story (Principle V).

## Format: `[ID] [P?] [Story] Description`

## Phase 1: Foundational

- [x] T001 Tests for the reference helper: id pattern (well-formed only), Markdown and plain styles, unknown id placeholder, untitled source, bracket escaping, id-safe truncation, direction label fallback, in `tests/unit/test_references.py`
- [x] T002 Implement `src/co_scientist/references.py`
- [x] T003 [P] Contract test for `GET /api/runs/{id}/sources` (shape, before planning, identity required) in `tests/contract/test_hosted_api.py`
- [x] T004 Implement the endpoint in `src/co_scientist/hosted/api.py` and `api.sources` in `src/co_scientist/hosted/ui/api.js`

## Phase 2: US1 + US2 — Web UI (P1)

- [x] T005 [US1] [US2] Tests: inline references in summary, rationale, experiment, reviews and debates become links or "unavailable source"; non-http URL stays text; hypothesis names show source titles as plain text; unlabelled clusters read "Unlabelled direction N" on both pages; no `src_`/`clu_` id in the rendered text, in `tests/ui/js/render.test.mjs`
- [x] T006 [US1] [US2] Implement `sourceText`, `plainSources`, `directionName` in `render.js`; pass sources through the run, tournament and hypothesis views; load them in `app.js`

## Phase 3: US3 — Export and CLI (P2)

- [x] T007 [US3] Tests: Markdown export links known ids and shows "unavailable source" in text and in the Sources list; JSON export unchanged; `hypotheses show` prints "title (url)", in `tests/unit/test_references.py`
- [x] T008 [US3] Apply the helper in `src/co_scientist/export.py` and `src/co_scientist/cli.py`

## Phase 4: Polish

- [x] T009 [P] Docs: 003 API contract row, 004 UI contract notes, `README.md` if user-visible text is described there
- [x] T010 Full local sequence

## Phase 5: US4 — Hypothesis mentions (P1)

- [x] T011 [US4] Failing tests: helper, Markdown export (withheld and unknown ids included), `hypotheses show`, in `tests/unit/test_references.py`; overview, feedback, hypothesis and tournament pages in `tests/ui/js/render.test.mjs`
- [x] T012 [US4] Implement in `references.py`, `export.py`, `cli.py`, `render.js` and `app.js`
- [x] T013 [US4] Docs: 004 and 006 UI contracts, `README.md`; full local sequence

## Dependencies

T001 → T002 → (T005, T007); T003 → T004 → T006. T009, T010 last. T011 → T012 → T013.
