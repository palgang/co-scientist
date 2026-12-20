# Tasks: Team Deployment on GCP (EU) with Scale-to-Zero Resumable Workers

**Input**: Design documents from `specs/003-gcp-team-workers/`
**Prerequisites**: [plan.md](./plan.md), [spec.md](./spec.md), [research.md](./research.md),
[data-model.md](./data-model.md), [contracts/api.md](./contracts/api.md), [quickstart.md](./quickstart.md)

**Tests**: Included (Principle V); within each phase write the tests first and see them fail.

## Format: `[ID] [P?] [Story] Description`

Stories: US1 resumable long runs, US2 sign-in and ownership, US3 idle cost and spend ceiling,
US4 steer/inspect/export through the API, US5 deploy and tear down.

## Phase 1: Setup

- [x] T001 Add the optional `hosted` extra (`fastapi`, `uvicorn`, and `anthropic[vertex]`) with `uv add --optional hosted`, committing `pyproject.toml` and `uv.lock` together

## Phase 2: Foundational

- [x] T002 [P] Contract tests for hosted records (round trip, `schema` version refused when newer, defaults) in `tests/unit/test_hosted_records.py`
- [x] T003 [P] Contract tests for `BlobStore` run against `LocalBlobStore` and `GcsBlobStore` over a stub Cloud Storage server: put/get/list/delete, `if_generation_match` success and conflict, missing objects, in `tests/unit/test_hosted_store.py`
- [x] T004 Implement `src/co_scientist/hosted/records.py`
- [x] T005 Implement `src/co_scientist/hosted/store.py` (`LocalBlobStore`, `GcsBlobStore` with the workstream A token helper)
- [x] T006 Implement `src/co_scientist/hosted/team.py` (settings with defaults, audit, run metadata with conditional updates, month spend totals)

## Phase 3: US2 — Sign-in and ownership (P1)

- [x] T007 [P] [US2] Unit tests for the access table in `tests/unit/test_hosted_access.py`
- [x] T008 [P] [US2] Unit tests for identity: IAP JWT accepted with the right audience and issuer, refused when missing, expired, wrong audience; development identity refused unless the store is local, in `tests/unit/test_hosted_identity.py`
- [x] T009 [US2] Implement `src/co_scientist/hosted/access.py` and `src/co_scientist/hosted/identity.py`

## Phase 4: US1 — Resumable long runs (P1)

- [x] T010 [P] [US1] Unit tests for leases (take, renew, refuse while held, take over after expiry, lost lease stops writes) and snapshots (consistent copy, stale generation refused) in `tests/unit/test_hosted_worker_parts.py`
- [x] T011 [US1] Integration test: a run created in the store is screened, planned and executed by segments with an in-process launcher and `FakeModelProvider`; a segment stopped at its soft deadline continues in the next one; a segment killed mid-task resumes without repeating completed tasks; repeated failures mark the run failed; a refused goal marks it refused, in `tests/integration/test_hosted_runs.py`
- [x] T012 [US1] Implement `src/co_scientist/hosted/snapshot.py` and `src/co_scientist/hosted/launcher.py`
- [x] T013 [US1] Implement `src/co_scientist/hosted/worker.py` and `co-scientist hosted worker` in `src/co_scientist/cli.py`

## Phase 5: US3 — Idle cost and spend ceiling (P1)

- [x] T014 [US3] Integration tests: the default budget applies; a run's cost limit is lowered to the team's remaining cap at segment start; reaching the cap mid-run stops the run gracefully; creating a run at the cap is refused; unpriced calls are reported separately, in `tests/integration/test_hosted_runs.py`
- [x] T015 [US3] Implement cap and spend handling in `worker.py` and `team.py`

## Phase 6: US4 — API (P2)

- [x] T016 [US4] Contract tests for every route in `contracts/api.md`: identities, roles, status codes, shapes matching the CLI JSON, steering written to the inbox and applied by the worker, export downloads, in `tests/contract/test_hosted_api.py`
- [x] T017 [US4] Implement `src/co_scientist/hosted/api.py` and `co-scientist hosted serve`

## Phase 7: US5 — Deploy and tear down (P2)

- [x] T018 [US5] `deploy/gcp/Dockerfile`, `deploy.sh`, `team.sh`, `teardown.sh`, `README.md` (resources, identities and roles, at-rest costs, teardown)
- [x] T019 [US5] Static checks of the scripts (`bash -n`, and a test that every resource `deploy.sh` creates is removed by `teardown.sh`) in `tests/unit/test_deploy_scripts.py`

## Phase 8: Polish

- [x] T020 [P] Docs: `README.md` (team deployment section), `docs/development.md` (`hosted` extra, running the API locally), `docs/models.md` (Vertex in a deployment)
- [x] T021 Full local sequence and security checks
- [ ] T022 Deploy to the configured GCP project, run a short real run, verify scale to zero and teardown (needs the project's APIs and roles; see the PR)

## Dependencies

Setup → Foundational → US2 → US1 → US3 → US4 → US5 → Polish. The API (US4) needs the worker
(US1) for its end-to-end tests; deployment needs everything.
