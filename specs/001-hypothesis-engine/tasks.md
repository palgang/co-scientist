# Tasks: Co-Scientist Hypothesis Engine

**Input**: Design documents from `specs/001-hypothesis-engine/`
**Prerequisites**: [plan.md](./plan.md), [spec.md](./spec.md), [research.md](./research.md),
[data-model.md](./data-model.md), [contracts/](./contracts/), [quickstart.md](./quickstart.md)

**Tests**: Included. Constitution Principle V (Test-First) makes tests mandatory: within each phase,
write the test tasks first and confirm they fail before implementing.

**Organization**: Tasks are grouped by user story so each story can be built and tested on its own.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on unfinished tasks)
- **[Story]**: User story the task belongs to (US1–US4)

---

## Phase 1: Setup

- [x] T001 Create `pyproject.toml` (Python 3.12, `uv`, deps from plan.md Technical Context, `co-scientist` console script) and the `src/co_scientist/` + `tests/` tree from plan.md
- [x] T002 [P] Configure ruff, mypy (strict for `co_scientist`) and pytest (asyncio mode, `live` marker skipped by default) in `pyproject.toml`
- [x] T003 [P] Add CI workflow running lint, type check and the offline test suite in `.github/workflows/ci.yml`
- [x] T004 [P] Write `README.md` with project overview, Spec Kit workflow and quickstart link; add `.gitignore` for workspaces and `.env`

---

## Phase 2: Foundational (blocks all user stories)

### Tests

- [x] T005 [P] Unit tests for Elo `expected`/`update` (symmetry, conservation, void matches) in `tests/unit/test_elo.py`
- [x] T006 [P] Unit tests for `select_pairs` and `converged` per `contracts/agents.md` in `tests/unit/test_pairing.py`
- [x] T007 [P] Unit tests for `BudgetTracker` (each budget dimension, 5% overrun bound) in `tests/unit/test_budget.py`
- [x] T008 [P] Unit tests for persisted task queue (enqueue, claim, retry up to `AgentTask.attempts` limit, `running → queued` on resume) in `tests/unit/test_task_queue.py`
- [x] T009 [P] Contract tests for `ContextMemory` round-trips of every record in data-model.md in `tests/contract/test_memory_store.py`
- [x] T010 [P] Contract tests for `ModelProvider` and `FakeModelProvider` (missing recording fails loudly, refusal surfaced) in `tests/contract/test_provider.py`
- [x] T011 [P] Unit tests for config loading and validation per `contracts/config.md` (default resolution, unknown profile, embedding profile on chat agent, CLI overrides, no secrets in snapshot) in `tests/unit/test_config.py`
- [x] T012 [P] Unit tests for the capability check and fallback selection per `contracts/agents.md` "Agent capability needs" in `tests/unit/test_capabilities.py`
- [x] T013 [P] Unit tests for structured output: native mode passthrough, prompted JSON, validation failure, one repair attempt in `tests/unit/test_structured.py`
- [x] T014 [P] Shared adapter contract suite (neutral messages, tools, stop-reason mapping, usage, refusal) run against local stub servers for the Anthropic and OpenAI-compatible protocols in `tests/contract/test_adapters.py` and `tests/fixtures/stub_servers.py`

### Implementation

- [x] T015 [P] Implement records in `src/co_scientist/models/` per data-model.md: `ResearchGoal`, `ModelProfile` + `Capabilities` + `Pricing`, `AgentModelAssignment`, `RunConfiguration` (defaults for `elo_initial`, `elo_k`, `debate_top_k`, `convergence_window`, `concurrency`), `Run` (status enum and transitions), `Hypothesis` + `Provenance` (incl. `Provenance.model_profile`, `Provenance.provider`), `Review` (`scores` 1–5, `verdict`), `TournamentMatch`, `Cluster`, `MetaReview`, `SourceRecord`, `AgentTask`, `ModelCallRecord`
- [x] T016 Implement `ContextMemory` interface and SQLite store with schema version table and WAL mode in `src/co_scientist/memory/store.py`, `sqlite_store.py`, `schema.sql`
- [x] T017 [P] Implement pure Elo math in `src/co_scientist/ranking/elo.py` using `RunConfiguration.elo_initial` and `RunConfiguration.elo_k` from data-model.md
- [x] T018 [P] Implement `select_pairs` and `converged` in `src/co_scientist/ranking/pairing.py` using `RunConfiguration.debate_top_k` and `RunConfiguration.convergence_window`
- [x] T019 [P] Implement `BudgetTracker` over `RunConfiguration.budget` and `Run.usage` in `src/co_scientist/supervisor/budget.py`
- [x] T020 Implement persisted task queue with bounded retries over `AgentTask.status` and `AgentTask.attempts` in `src/co_scientist/supervisor/task_queue.py`
- [x] T021 [P] Implement provider interfaces (`ModelProvider`, `Capabilities`, neutral message/tool/stop-reason types, `LiteratureSource`, `SimilarityBackend`) in `src/co_scientist/providers/base.py`
- [x] T022 [P] Implement `FakeModelProvider` with recording/replay in `src/co_scientist/providers/fake.py`
- [x] T023 Implement `AnthropicProvider` (Messages API, direct/Bedrock/Vertex platforms, native structured outputs, streaming, effort, built-in web search, refusal handling, usage capture into `ModelCallRecord`) in `src/co_scientist/providers/anthropic_provider.py`
- [x] T024 Implement `OpenAICompatibleProvider` (Chat Completions via `openai` SDK with `base_url`; json_schema/json_mode/none; tool calling; `reasoning_effort` where declared; chat and embeddings) for OpenAI and on-prem servers in `src/co_scientist/providers/openai_compatible.py`
- [x] T025 [P] Implement optional `GeminiProvider` behind the `gemini` extra in `src/co_scientist/providers/gemini_provider.py`
- [x] T026 [P] Implement structured output strategies (native vs prompted JSON, Pydantic validation, one repair attempt, mode recorded in `ModelCallRecord.structured_output_mode`) in `src/co_scientist/providers/structured.py`
- [x] T027 [P] Implement provider-neutral client-side tool loop in `src/co_scientist/providers/tool_loop.py`
- [x] T028 Implement provider registry: build adapters from `ModelProfile`, resolve `AgentModelAssignment` per agent, capability check and fallback selection, refuse with exit code 5 when unmet, in `src/co_scientist/providers/registry.py`
- [x] T029 [P] Implement `co-scientist.toml` loading and validation into `ModelProfile` (all fields in data-model.md) and `AgentModelAssignment`, `RunConfiguration.default_model`, `RunConfiguration.agent_models`, `RunConfiguration.embedding_model`, `RunConfiguration.literature_source`; keys from `ModelProfile.api_key_env` only, in `src/co_scientist/config.py`
- [x] T030 [P] Implement agent base protocol, `AgentContext` and versioned prompt loading in `src/co_scientist/agents/base.py`

**Checkpoint**: storage, queue, budget, ranking math and providers work in isolation.

---

## Phase 3: User Story 1 — Ranked hypotheses for a goal (P1) 🎯 MVP

**Goal**: Goal in, safety-screened, generated, reviewed and tournament-ranked hypotheses out.

**Independent test**: Integration run with recordings yields at least 10 ranked hypotheses, each with
a review and at least 3 matches (SC-001); a disallowed goal is refused (SC-007).

### Tests

- [x] T031 [P] [US1] Contract tests for Generation, Reflection and Ranking I/O schemas in `tests/contract/test_agents_us1.py`
- [x] T032 [P] [US1] Unit tests for the goal safety screen (refusal path, model refusal treated as failed screen) in `tests/unit/test_safety.py`
- [x] T033 [P] [US1] Integration test: end-to-end run with `FakeModelProvider` in `tests/integration/test_us1_ranked_hypotheses.py`
- [x] T034 [P] [US1] Integration test: mixed-provider run (agents split across Anthropic and OpenAI-compatible stub servers) and on-prem-only run (OpenAI-compatible stub + local corpus) asserting no calls to other hosts, in `tests/integration/test_us1_model_config.py`
- [x] T035 [P] [US1] Contract tests for `goal new`, `run plan`, `run start`, `hypotheses list/show` output shapes in `tests/contract/test_cli_us1.py`

### Implementation

- [x] T036 [P] [US1] Implement goal safety screen setting `ResearchGoal.safety_verdict` and `ResearchGoal.safety_reason` in `src/co_scientist/supervisor/safety.py` and `src/co_scientist/prompts/safety_screen.md`
- [x] T037 [P] [US1] Implement built-in search literature source (provider web search/fetch → `SourceRecord`) in `src/co_scientist/literature/builtin_search.py`
- [x] T038 [P] [US1] Implement scholarly API literature source (Europe PMC, arXiv) usable with any model in `src/co_scientist/literature/scholarly_api.py`
- [x] T039 [P] [US1] Implement local corpus literature source (BM25 over a folder of PDF/text, no network) in `src/co_scientist/literature/local_corpus.py`
- [x] T040 [US1] Implement Generation agent (literature exploration and simulated debate methods, fills `Hypothesis.provenance`, `Hypothesis.citations` from `SourceRecord` ids only) in `src/co_scientist/agents/generation.py` and `src/co_scientist/prompts/generation_*.md`
- [x] T041 [US1] Implement Reflection agent (initial and full reviews; `Review.scores`, `Review.verdict`; `unsafe` sets `Hypothesis.status` to withheld) in `src/co_scientist/agents/reflection.py` and `src/co_scientist/prompts/reflection_*.md`
- [x] T042 [US1] Implement Ranking agent (single-turn and debate formats; void on unparsable verdict per `TournamentMatch.winner_id`) in `src/co_scientist/agents/ranking.py` and `src/co_scientist/prompts/ranking_*.md`
- [x] T043 [US1] Implement Supervisor: draft `RunConfiguration` from goal, worker pool, generate → review → rank scheduling, budget stop, `Run.status` transitions in `src/co_scientist/supervisor/supervisor.py`
- [x] T044 [US1] Implement CLI commands `models list`, `models check`, `goal new`, `run plan` (with `--model`, `--default-model`), `run edit`, `run start`, `hypotheses list`, `hypotheses show` per `contracts/cli.md` in `src/co_scientist/cli.py`
- [x] T045 [US1] Record fixture responses for the US1 integration test in `tests/fixtures/recordings/us1/`

**Checkpoint**: MVP usable from the CLI.

---

## Phase 4: User Story 2 — Iterative improvement (P2)

**Goal**: Evolution, Proximity and Meta-review close the loop and produce a research overview.

**Independent test**: Multi-iteration integration run shows lineage, cluster-aware pairing, feedback
in later prompts, and an overview.

### Tests

- [x] T046 [P] [US2] Contract tests for Proximity, Evolution and Meta-review I/O schemas in `tests/contract/test_agents_us2.py`
- [x] T047 [P] [US2] Integration test: three-iteration run in `tests/integration/test_us2_evolution.py`

### Implementation

- [x] T048 [P] [US2] Implement similarity backends (embedding profile via `RunConfiguration.embedding_model`, model-judged, TF-IDF) in `src/co_scientist/similarity.py`
- [x] T049 [US2] Implement Proximity agent producing `Cluster.member_ids` and `Cluster.duplicate_pairs` in `src/co_scientist/agents/proximity.py`
- [x] T050 [US2] Implement Evolution agent (six strategies; parents recorded in `Provenance.parent_ids`) in `src/co_scientist/agents/evolution.py` and `src/co_scientist/prompts/evolution_*.md`
- [x] T051 [US2] Implement Meta-review agent (`MetaReview.kind` feedback and overview, `MetaReview.directions`) in `src/co_scientist/agents/meta_review.py` and `src/co_scientist/prompts/meta_review_*.md`
- [x] T052 [US2] Extend Supervisor: iterations, adaptive agent mix, feedback injection, convergence stop, overview on stop in `src/co_scientist/supervisor/supervisor.py`
- [x] T053 [US2] Add Reflection deep-verification review kind in `src/co_scientist/agents/reflection.py`
- [x] T054 [US2] Implement Markdown and JSON export with overview in `src/co_scientist/export.py` and `export` command in `src/co_scientist/cli.py`

### Review follow-ups (PR 2)

- [x] T054a [US2] Tests for the follow-ups in `tests/unit/test_review_followups.py` and `tests/integration/test_us2_finalization.py`
- [x] T054b [US2] Record the iteration on `Review` and `TournamentMatch`; scope feedback and deep verification to one iteration in `src/co_scientist/agents/meta_review.py` and `src/co_scientist/supervisor/supervisor.py`
- [x] T054c [US2] Use only the current clustering (`current_clusters`) for duplicate flags, the overview and exports
- [x] T054d [US2] Sparse TF-IDF off the event loop, and metered embedding calls (`EmbeddingClient`) in `src/co_scientist/similarity.py` and `src/co_scientist/providers/registry.py`
- [x] T054e [US2] Evolution: literature plan for grounding, and parents' sources stay citable, in `src/co_scientist/agents/evolution.py`
- [x] T054f [US2] Scheduling: running Proximity holds evolution and ranking; evolution waits for a ranking round; convergence ignores history from before a leader was removed
- [x] T054g [US2] Finalization: budget reserve for feedback and overview with a plain-overview fallback, drain in-flight work, feedback for an unfinished iteration, and no new iteration on resume past the limit, in `src/co_scientist/supervisor/supervisor.py` and `budget.py`

---

## Phase 5: User Story 3 — Scientist steering (P3)

**Goal**: Scientist hypotheses, reviews and marks feed the loop; runs pause and resume.

**Independent test**: Pause, add hypothesis and review, resume; the hypothesis is rated and the
review reaches the meta-review; no finished task reruns (SC-006).

- [x] T055 [P] [US3] Integration test for pause, steer and resume in `tests/integration/test_us3_steering.py`
- [x] T056 [P] [US3] Contract tests for `hypotheses add`, `review add`, `hypotheses mark`, `run pause` in `tests/contract/test_cli_us3.py`
- [x] T057 [US3] Support scientist-authored `Hypothesis.author` and `Review.reviewer`, and `Hypothesis.scientist_mark` effects on ranking in `src/co_scientist/supervisor/supervisor.py`
- [x] T058 [US3] Implement pause/resume (re-queue `running` tasks, respect remaining budget) in `src/co_scientist/supervisor/supervisor.py` and `task_queue.py`
- [x] T059 [US3] Implement CLI commands `hypotheses add`, `review add`, `hypotheses mark`, `run pause` in `src/co_scientist/cli.py`

---

## Phase 6: User Story 4 — Progress and cost (P4)

**Goal**: Live status and full audit of model calls.

**Independent test**: `status` mid-run shows leaderboard, budget and task counts; each call has a
`ModelCallRecord`.

- [x] T060 [P] [US4] Integration test for status and budget stop in `tests/integration/test_us4_status.py`
- [x] T061 [US4] Persist `ModelCallRecord` for every call from every adapter (all fields in data-model.md; `estimated_cost_usd` None when `ModelProfile.pricing` is unknown) in `src/co_scientist/providers/registry.py` and `src/co_scientist/memory/sqlite_store.py`
- [x] T062 [US4] Implement `status` command with leaderboard and budget view (rich) in `src/co_scientist/cli.py`

---

## Phase 7: Polish & Cross-Cutting

- [x] T063 [P] Opt-in live smoke tests against the real Claude API and a local OpenAI-compatible server (Ollama or vLLM) in `tests/live/test_live_smoke.py`
- [x] T064 [P] Example configs (`examples/config/mixed.toml`, `examples/config/on-prem.toml`) and a model configuration guide in `docs/models.md`
- [x] T065 [P] Curated disallowed-goal fixtures for SC-007 in `tests/fixtures/safety/`
- [x] T066 [P] Prompt-version audit: every prompt file has a version header recorded in `Provenance.prompt_version`
- [x] T067 Run `quickstart.md` scenarios and fix gaps
- [x] T068 Draft an expert-evaluation protocol for SC-004 in `docs/evaluation.md`

---

## Phase 8: Stopped runs keep unreviewed hypotheses, and status explains failed tasks

- [x] T069 [US3] Test, then keep hypotheses awaiting review when a run stops but can be resumed (FR-014), in `tests/integration/test_budget_raise.py` and `src/co_scientist/supervisor/supervisor.py`
- [x] T070 [US4] Tests, then `task_failures` in the status (FR-027), in `tests/unit/test_task_failures.py`, `src/co_scientist/views.py`, `src/co_scientist/cli.py` and `src/co_scientist/hosted/api.py`
- [x] T071 [US4] Tests, then the reasons on the run page (FR-027), in `tests/ui/js/render.test.mjs` and `src/co_scientist/hosted/ui/render.js`

---

## Dependencies & Execution Order

- Setup (Phase 1) → Foundational (Phase 2) → user stories.
- US1 depends only on Foundational. US2 builds on US1's agents and Supervisor. US3 and US4 depend on
  US1 and can proceed in parallel with US2.
- Within a phase: tests first (must fail), then records, then agents and services, then CLI.

## Parallel Example: Phase 2

```text
T005–T014   # all test files, in parallel
T015, T017, T018, T019, T021, T022, T025, T026, T027, T029, T030   # independent modules, in parallel
```

## Implementation Strategy

1. **MVP**: Phases 1–3 (through T045). Stop and validate with quickstart Scenarios 1, 5 (per-agent and on-prem models) and 6 (safety).
2. **Loop**: Phase 4 adds the self-improvement loop; validate Scenario 2.
3. **Collaboration and visibility**: Phases 5 and 6; validate Scenarios 3 and 4.
4. **Polish**: Phase 7.
