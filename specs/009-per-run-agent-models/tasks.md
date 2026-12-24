# Tasks: Per-run, per-agent model selection

**Input**: [spec.md](./spec.md), [plan.md](./plan.md), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/](./contracts/)

**Tests**: written first for each story (Principle V).

## Format: `[ID] [P?] [Story] Description`

## Phase 1: Setup

None: no new dependency or configuration.

## Phase 2: Foundational

- [x] T001 Unit tests for the shared rules in `tests/unit/test_model_choice.py`: assignable agents, Gemini eligibility on both routes, every refusal of contracts/api.md, no location or host in a message, labels and summaries
- [x] T002 Implement `src/co_scientist/model_choice.py` (FR-004, FR-005, FR-011, FR-013)
- [x] T003 Tests in `tests/unit/test_hosted_records.py`: `allowed_models` and `RunMeta.models` round trip, and records stored before the feature load
- [x] T004 Add `TeamSettings.allowed_models`, `RunModels`, `RunMeta.models` in `src/co_scientist/hosted/records.py` (FR-006, FR-018)
- [x] T005 Give the API the deployment's configuration in `src/co_scientist/hosted/runtime.py` and `src/co_scientist/cli.py`, tested in `tests/unit/test_hosted_runtime.py`

## Phase 3: US5 — The safety screen cannot be weakened (P1)

- [x] T006 [US5] Tests: `apply_overrides` refuses safety and keeps its model and settings under `--default-model`, in `tests/unit/test_config.py`
- [x] T007 [US5] Implement in `src/co_scientist/config.py` (FR-012)

## Phase 4: US2 — Admin manages the allowed models (P1)

- [x] T008 [US2] Contract tests in `tests/contract/test_hosted_models_api.py`: admin list and save, 403 for members, 422 for ineligible names, stale names, audit entry, settings visibility and preservation
- [x] T009 [US2] Implement `GET|PUT /api/admin/models` and the settings rules in `src/co_scientist/hosted/api.py`, `src/co_scientist/hosted/team.py` (FR-009, FR-010)
- [x] T010 [P] [US2] Client, route and render tests, then the admin screen, in `tests/ui/js/` and `src/co_scientist/hosted/ui/`

## Phase 5: US1 — Choose a model for each agent (P1)

- [x] T011 [US1] Contract tests in `tests/contract/test_hosted_models_api.py`: `GET /api/models`; `POST /api/runs` accepts, records and refuses (unknown agent, not allowed, safety, embedding, capability, region)
- [x] T012 [US1] Implement `GET /api/models` and `models` on `POST /api/runs` in `src/co_scientist/hosted/api.py` (FR-001 to FR-004)
- [x] T013 [P] [US1] Render tests, then the "Models" section and form body, in `tests/ui/js/` and `src/co_scientist/hosted/ui/`

## Phase 6: US3 — The choice sticks (P2)

- [x] T014 [US3] Worker tests in `tests/integration/test_hosted_run_models.py`: every call uses its assigned model, across a pause, a new worker, changed defaults, a changed allow-list and a redefined profile; safety calls use the deployment's model; an unpriced model is counted as unknown price; a run without `models` still works
- [x] T015 [US3] Implement in `src/co_scientist/hosted/worker.py` (FR-006, FR-008, FR-016)
- [x] T016 [P] [US3] Render test, then the assignment on the run page, in `src/co_scientist/hosted/ui/render.js` (FR-007)
- [x] T017 [US3] Tests, then redaction of the hosted JSON export and status messages, in `src/co_scientist/export.py`, `src/co_scientist/hosted/redact.py`, `src/co_scientist/hosted/api.py` (FR-017)

## Phase 7: US4 — Same capability from the CLI (P2)

- [x] T018 [US4] Tests in `tests/contract/test_cli_models.py`: safety refused, deployment allow-list honoured, no allow-list without a deployment, and one shared set of assignments giving the same answer in the CLI and the API (SC-004)
- [x] T019 [US4] Implement in `src/co_scientist/cli.py` (FR-005, FR-015)

## Phase 8: Polish

- [x] T020 [P] Docs: `README.md`, `docs/models.md`, `deploy/gcp/README.md`, pointers from the 001, 003 and 004 contracts
- [x] T021 Browser check against the local API with fake data
- [x] T022 Full local sequence (`docs/development.md`)

## Phase 9: US6 — Every Gemini model on the list (P1)

- [x] T023 [US6] Unit tests in `tests/unit/test_gemini_catalogue.py`: entries are valid, project and location choice, precedence of configured profiles, region policy, only chosen entries in a run, prices and notes
- [x] T024 [US6] Catalogue `src/co_scientist/gemini_models.toml` and `src/co_scientist/gemini_catalogue.py`, used by `src/co_scientist/model_choice.py` (FR-019 to FR-022)
- [x] T025 [US6] Contract and integration tests, then the API, worker and CLI, in `tests/contract/`, `tests/integration/test_hosted_run_models.py`, `src/co_scientist/hosted/{api,worker}.py`, `src/co_scientist/cli.py`
- [x] T026 [P] [US6] Render tests, then notes, refused models and "Tick all" on the admin screen, in `tests/ui/js/` and `src/co_scientist/hosted/ui/`
- [x] T027 [US6] Docs, browser check, full local sequence

## Dependencies

Foundational → US5 → US2 → US1 → US3 → US4 → Polish. US1 needs an allow-list to offer (US2); US3
needs a recorded choice (US1). UI tasks marked [P] touch other files than their API counterparts.

## Implementation Strategy

US5, US2 and US1 are the MVP. All stories ship in one pull request, because the issue's criteria
cover them together.
