# Tasks: Model Gateway on Vertex AI with a Region Allow-List

**Input**: Design documents from `specs/002-vertex-model-gateway/`
**Prerequisites**: [plan.md](./plan.md), [spec.md](./spec.md), [research.md](./research.md),
[data-model.md](./data-model.md), [contracts/config.md](./contracts/config.md),
[quickstart.md](./quickstart.md)

**Tests**: Included (Principle V). Within each phase, write the test tasks first and confirm they
fail before implementing.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on unfinished tasks)
- **[Story]**: US1 gateway routing, US2 region policy, US3 recording and cost, US4 capabilities

---

## Phase 1: Setup

- [x] T001 Add the optional `vertex` extra (`anthropic[vertex]`) with `uv add --optional vertex`, committing `pyproject.toml` and `uv.lock` together

## Phase 2: Foundational

### Tests

- [x] T002 [P] Unit tests for the configuration model: `platform = "vertex"` accepted for `openai_compatible`, gateway profiles require `project_id` and `region`, refuse `api_key_env`; `pricing.endpoint_premium` applied in `Pricing.cost` in `tests/unit/test_gateway_config.py`
- [x] T003 [P] Unit tests for parsing `[region_policy]` (mode, `eu_hosts`, `extra_eu_locations`, `allow` entries with required `reason`; unknown keys refused with file and key) in `tests/unit/test_gateway_config.py`
- [x] T004 [P] Contract test: records written with the new optional fields load in place, and records written before this feature load with defaults, in `tests/contract/test_memory_store.py`

### Implementation

- [x] T005 Extend `ModelProfile`, `Pricing` and add `RegionPolicy`/`RegionAllowEntry` in `src/co_scientist/models/model_config.py`
- [x] T006 Parse `[region_policy]` and apply the gateway profile rules in `src/co_scientist/config.py` (`AppConfig.region_policy`)
- [x] T007 Add `publisher`, `requested_model`, `location`, `region_class`, `usage_reported` to `ModelCallRecord` in `src/co_scientist/models/telemetry.py` and `location`, `region_class` to `Provenance` in `src/co_scientist/models/hypothesis.py`

## Phase 3: User Story 2 — Region policy (P1)

### Tests

- [x] T008 [P] [US2] Pure unit tests for classification: `eu` and each built-in EU region are EU; `global`, `us`, `europe-west2`, `europe-west6` and an unknown region are non-EU; `extra_eu_locations` extends the list; non-gateway profiles classified by host via `eu_hosts`; allow entries match model and location exactly, in `tests/unit/test_region_policy.py`
- [x] T009 [P] [US2] Unit tests: `check_capabilities` reports a region problem naming profile, model and location for every refused profile, including profiles no agent uses; no policy means no problems, in `tests/unit/test_region_policy.py`
- [x] T010 [P] [US2] Unit test: `ProviderRegistry.get` refuses a refused profile before building a provider (so a `--model` override or a later resume cannot reach it), in `tests/unit/test_region_policy.py`
- [x] T011 [US2] CLI contract test: `models check` and `run start` exit 5 with the policy message; `models check` shows `eu`, `non-eu (allow-listed)` or `refused` per profile, in `tests/contract/test_cli_gateway.py`

### Implementation

- [x] T012 [US2] Implement `src/co_scientist/providers/region_policy.py` (EU location list, `classify`, `policy_problems`, `RegionPolicyError`)
- [x] T013 [US2] Enforce in `ProviderRegistry` (constructor takes the policy; `get` refuses) and in `check_capabilities`/`plan_agents` in `src/co_scientist/providers/registry.py`; pass the policy everywhere a registry is built in `src/co_scientist/cli.py`
- [x] T014 [US2] Show the region column in `models check` / `models list` in `src/co_scientist/cli.py`

## Phase 4: User Story 1 — Gateway routing (P1)

### Tests

- [x] T015 [P] [US1] Unit tests for the Vertex host and base URL derived from the location (`global`, `eu`, `us`, a region) in `tests/unit/test_vertex_auth.py`
- [x] T016 [P] [US1] Unit tests for the access-token helper with a fake credential source: refreshes when expired, never exposes the token in `repr`, errors name the missing extra or missing credentials without secrets, in `tests/unit/test_vertex_auth.py`
- [x] T017 [US1] Contract test against the stub gateway: an `openai_compatible` Vertex profile calls `/v1/projects/P/locations/L/endpoints/openapi/chat/completions` with the bearer token and the publisher-prefixed model, in `tests/contract/test_vertex_gateway.py`
- [x] T018 [US1] Contract test: the Anthropic adapter on Vertex drops the `web_fetch` built-in and records it in `dropped_settings`, in `tests/contract/test_vertex_gateway.py`

### Implementation

- [x] T019 [US1] Implement `src/co_scientist/providers/vertex_auth.py` (host derivation, ADC token helper behind a small credential protocol)
- [x] T020 [US1] Vertex support in `src/co_scientist/providers/openai_compatible.py` (base URL from location, token per request)
- [x] T021 [US1] Drop `web_fetch` on Vertex in `src/co_scientist/providers/anthropic_provider.py`

## Phase 5: User Story 3 — Recording and cost (P2)

### Tests

- [x] T022 [P] [US3] Unit tests: `AgentLLM` and `EmbeddingClient` record publisher, requested and served model, location, region class and `usage_reported`; cost includes `endpoint_premium`; unknown price stays `None`, in `tests/unit/test_gateway_recording.py`
- [x] T023 [US3] Integration test: a run over `FakeModelProvider` with an EU gateway profile and an allow-listed non-EU profile records region class per call, sets provenance location on generated and evolved hypotheses, lists `non_eu_processing` in `status --json` and both export formats; an EU-only run lists none, in `tests/integration/test_gateway_run.py`

### Implementation

- [x] T024 [US3] Record the new fields in `src/co_scientist/providers/registry.py` (`AgentLLM._record`, `_record_error`, `EmbeddingClient.embed`)
- [x] T025 [US3] Set provenance `location` and `region_class` in `src/co_scientist/agents/generation.py` and `src/co_scientist/agents/evolution.py`
- [x] T026 [US3] `non_eu_processing` in `status` (`src/co_scientist/cli.py`) and export (`src/co_scientist/export.py`)

## Phase 6: User Story 4 — Capabilities and examples (P2)

- [x] T027 [P] [US4] Test: every shipped example configuration loads, passes the region policy, and resolves a plan with no problems for every agent, in `tests/integration/test_us1_model_config.py`
- [x] T028 [US4] Add `examples/config/vertex-eu.toml` (Claude on `eu` with the premium, a Gemini profile on an EU region, an allow-listed non-EU example commented out)

## Phase 7: Polish

- [x] T029 [P] Update `docs/models.md` (Vertex gateway, region policy, premium), `README.md` (configuration pointer), `specs/001-hypothesis-engine/contracts/config.md` (link to this contract) and `docs/development.md` (the `vertex` extra)
- [ ] T030 Opt-in live test `tests/live/test_vertex_live.py` (marked `live`): one call per route against a real project, verifying hosts, usage and served model. Not run without explicit authorization
- [x] T031 Full local sequence from `CLAUDE.md` and security checks; record results in the PR

## Dependencies

Setup → Foundational → US2 → US1 → US3 → US4 → Polish. US2 comes first because enforcement is
what makes the gateway safe to enable; US1's adapters are tested with the policy already active.
