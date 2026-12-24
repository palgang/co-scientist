# Tasks: Web UI for Submitting, Steering and Inspecting Runs

**Input**: [spec.md](./spec.md), [plan.md](./plan.md), [research.md](./research.md), [contracts/ui.md](./contracts/ui.md)

**Tests**: written first for each story (Principle V).

## Format: `[ID] [P?] [Story] Description`

## Phase 1: Setup

- [x] T001 Serve `src/co_scientist/hosted/ui/` at `/` from the API behind the identity check, and include it in the package; tests in `tests/ui/test_ui_served.py`
- [x] T002 Run `node --test tests/ui/js` from pytest (`tests/ui/test_ui_js.py`): fail in CI without Node, skip locally

## Phase 2: Foundational

- [x] T003 [P] Tests for the API client: JSON errors with messages, session expiry (401 or redirect), 404, cold-start loading, in `tests/ui/js/api.test.mjs`
- [x] T004 Implement `ui/api.js`
- [x] T005 [P] Tests for shared rendering: text never interpreted as HTML, unverified label, provenance with non-EU flag, permission rule (`canChange`, state rules), in `tests/ui/js/render.test.mjs`
- [x] T006 Implement the shared parts of `ui/render.js`

## Phase 3: US1 — Submit and follow (P1)

- [x] T007 [US1] Tests: submit form builds the API body (lines to lists, budget), refusal and cap messages shown, progress view renders status, budget, tasks, leaderboard and withheld count; polling stops when the run is final
- [x] T008 [US1] Implement the runs, new-run and run views in `ui/render.js` and `ui/app.js`

## Phase 4: US2 — Hypothesis detail (P1)

- [x] T009 [US2] Tests: detail renders reviews, matches with outcomes, rating history (chart and table), cluster, lineage links, sources as links, provenance and the unverified label
- [x] T010 [US2] Implement the hypothesis view

## Phase 5: US3 — Steering (P2)

- [x] T011 [US3] Tests: owner/admin see controls and requests carry the right bodies; other members see none; a refused request shows its message
- [x] T012 [US3] Implement steering controls (add hypothesis, review, mark, pause, resume, delete)

## Phase 6: US4 — Tournament (P2)

- [x] T013 [US4] Tests: leaderboard, rating history, match list with debate and winner, clusters as directions
- [x] T014 [US4] Implement the tournament view

## Phase 7: US5 — Run list and export (P3)

- [x] T015 [US5] Tests: run list rows (owner, state, spend), pagination over 50 rows, export links to the API's files
- [x] T016 [US5] Implement pagination and export links

## Phase 8: Polish

- [x] T017 Accessibility pass: labels, focus, `aria-live` status, contrast
- [x] T018 [P] Docs: `README.md` (web UI), `deploy/gcp/README.md`, `docs/development.md` (UI tests)
- [x] T019 Manual walkthrough with Playwright against the local API with fake data (`tests/ui/walkthrough.mjs`), screenshots in the PR
- [x] T020 Full local sequence
- [x] T021 Deploy to the GCP project and open the UI through IAP (needs a member who can sign in)

## Phase 9: Error handling polish (#35)

Tests first, in `tests/ui/js/`; the rules are in [contracts/ui.md](./contracts/ui.md).

- [x] T022 Retry only transient failures: an error in the page itself is shown, an unreadable answer counts as a network failure
- [x] T023 Returning to the tab does not reload a run that is over
- [x] T024 A refused request's message can be dismissed, and is not drawn over another view
- [x] T025 A permanent error during a background refresh leaves a form being edited in place
- [x] T026 Back off polling after consecutive failures
- [x] T027 Test that `index.html` has nothing inline for the content security policy to block
- [x] T028 Extend `tests/ui/walkthrough.mjs` with T022–T026 and run it

## Dependencies

Setup → Foundational → US1 → US2 → US3 → US4 → US5 → Polish → Error handling polish.
