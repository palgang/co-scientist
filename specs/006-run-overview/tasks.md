# Tasks: Research Overview on the Run Page

**Input**: [spec.md](./spec.md), [plan.md](./plan.md), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/](./contracts/)

**Tests**: written first for each story (Principle V).

## Format: `[ID] [P?] [Story] Description`

## Phase 1: Setup

None: no new dependency, module or configuration.

## Phase 2: Foundational

- [x] T001 Test that `export.visible_meta_reviews` drops a meta-review written before a withholding (including a pending unsafe review) and removes withheld ids from directions, and that `export.collect` gives the same overview and feedback, in `tests/unit/test_lifecycle_and_export.py`
- [x] T002 Extract the meta-review filter from `export.collect` into `export.visible_meta_reviews` in `src/co_scientist/export.py`, and use it from `collect` (data-model.md: `MetaReview.created_at`, `MetaReview.directions`)
- [x] T003 Contract tests for `GET /api/runs/{id}/overview` in `tests/contract/test_hosted_api.py`: 401 without identity, `null`s before planning, a completed run's overview equals the JSON export's, latest feedback by iteration, a withheld hypothesis never appears
- [x] T004 Implement `GET /api/runs/{id}/overview` in `src/co_scientist/hosted/api.py` (contracts/api.md)
- [x] T005 [P] Test and add `overview(id)` to the client in `tests/ui/js/api.test.mjs`, `src/co_scientist/hosted/ui/api.js`

## Phase 3: US1 — Read a finished run's overview (P1)

- [x] T006 [US1] Render tests in `tests/ui/js/render.test.mjs`: overview text, directions with titles, summaries, hypothesis links by title with the unverified label (id when unknown), next experiments; markup kept as text; source ids shown by title (specs/005); section before "Progress"
- [x] T007 [US1] Implement the overview section in `runView` (`src/co_scientist/hosted/ui/render.js`) and load the overview with the hypothesis list in `src/co_scientist/hosted/ui/app.js`; keep line breaks in `styles.css`

## Phase 4: US2 — Know why there is no overview yet (P1)

- [x] T008 [US2] Render tests: "will be written when the run finishes" for queued, running, between segments, paused, stopped; "finished without a research overview" for completed, failed; no section before planning or when refused
- [x] T009 [US2] Implement the no-overview messages

## Phase 5: US3 — Latest meta-review feedback (P2)

- [x] T010 [US3] Render tests: latest feedback with its iteration number; none shown without feedback
- [x] T011 [US3] Implement the feedback block

## Phase 6: Polish

- [x] T012 [P] Docs: `README.md` (web UI run page), `specs/003-gcp-team-workers/contracts/api.md` and `specs/004-web-ui/contracts/ui.md` point to this feature's contract additions
- [x] T013 Full local sequence (`docs/development.md`)
- [x] T014 Browser check against the local API with fake data, screenshot in the PR

## Phase 7: Use the page width (FR-010)

- [x] T015 Render test in `tests/ui/js/render.test.mjs`: a direction's summary and its hypotheses and experiments are separate parts, and empty parts leave no gap
- [x] T016 Lay out the overview section in `src/co_scientist/hosted/ui/render.js` and `styles.css`; browser check at wide, laptop and phone widths

## Dependencies

Foundational (T001–T005) → US1 → US2 → US3 → Polish. US2 and US3 touch the same function as US1,
so they follow it rather than run in parallel.

## Implementation Strategy

US1 and US2 together are the MVP (the issue's acceptance criteria); US3 is the issue's optional
extra and is small enough to ship in the same pull request.
