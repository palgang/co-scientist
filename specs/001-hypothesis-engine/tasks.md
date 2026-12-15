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

- [ ] T001 Create `pyproject.toml` (Python 3.12, `uv`, deps from plan.md Technical Context, `co-scientist` console script) and the `src/co_scientist/` + `tests/` tree from plan.md
- [ ] T002 [P] Configure ruff, mypy (strict for `co_scientist`) and pytest (asyncio mode, `live` marker skipped by default) in `pyproject.toml`
- [ ] T003 [P] Add CI workflow running lint, type check and the offline test suite in `.github/workflows/ci.yml`
- [ ] T004 [P] Write `README.md` with project overview, Spec Kit workflow and quickstart link; add `.gitignore` for workspaces and `.env`

---

## Phase 2: Foundational (blocks all user stories)

### Tests

- [ ] T005 [P] Unit tests for Elo `expected`/`update` (symmetry, conservation, void matches) in `tests/unit/test_elo.py`
- [ ] T006 [P] Unit tests for `select_pairs` and `converged` per `contracts/agents.md` in `tests/unit/test_pairing.py`
- [ ] T007 [P] Unit tests for `BudgetTracker` (each budget dimension, 5% overrun bound) in `tests/unit/test_budget.py`
- [ ] T008 [P] Unit tests for persisted task queue (enqueue, claim, retry up to `AgentTask.attempts` limit, `running → queued` on resume) in `tests/unit/test_task_queue.py`
- [ ] T009 [P] Contract tests for `ContextMemory` round-trips of every record in data-model.md in `tests/contract/test_memory_store.py`
- [ ] T010 [P] Contract tests for `ModelProvider` and `FakeModelProvider` (missing recording fails loudly, refusal surfaced) in `tests/contract/test_provider.py`

### Implementation

- [ ] T011 [P] Implement records in `src/co_scientist/models/` per data-model.md: `ResearchGoal`, `RunConfiguration` (defaults for `elo_initial`, `elo_k`, `debate_top_k`, `convergence_window`, `concurrency`), `Run` (status enum and transitions), `Hypothesis` + `Provenance`, `Review` (`scores` 1–5, `verdict`), `TournamentMatch`, `Cluster`, `MetaReview`, `SourceRecord`, `AgentTask`, `ModelCallRecord`
- [ ] T012 Implement `ContextMemory` interface and SQLite store with schema version table and WAL mode in `src/co_scientist/memory/store.py`, `sqlite_store.py`, `schema.sql`
- [ ] T013 [P] Implement pure Elo math in `src/co_scientist/ranking/elo.py` using `RunConfiguration.elo_initial` and `RunConfiguration.elo_k` from data-model.md
- [ ] T014 [P] Implement `select_pairs` and `converged` in `src/co_scientist/ranking/pairing.py` using `RunConfiguration.debate_top_k` and `RunConfiguration.convergence_window`
- [ ] T015 [P] Implement `BudgetTracker` over `RunConfiguration.budget` and `Run.usage` in `src/co_scientist/supervisor/budget.py`
- [ ] T016 Implement persisted task queue with bounded retries over `AgentTask.status` and `AgentTask.attempts` in `src/co_scientist/supervisor/task_queue.py`
- [ ] T017 [P] Implement provider interfaces (`ModelProvider`, `LiteratureSource`, `SimilarityBackend`) in `src/co_scientist/providers/base.py`
- [ ] T018 [P] Implement `FakeModelProvider` with recording/replay in `src/co_scientist/providers/fake.py`
- [ ] T019 Implement `AnthropicProvider` (Messages API, structured outputs, streaming, per-agent model and effort, refusal handling, usage capture into `ModelCallRecord`) in `src/co_scientist/providers/anthropic_provider.py`
- [ ] T020 [P] Implement settings loading (per-agent model/effort, defaults, credentials from environment only) in `src/co_scientist/config.py`
- [ ] T021 [P] Implement agent base protocol, `AgentContext` and versioned prompt loading in `src/co_scientist/agents/base.py`

**Checkpoint**: storage, queue, budget, ranking math and providers work in isolation.

---

## Phase 3: User Story 1 — Ranked hypotheses for a goal (P1) 🎯 MVP

**Goal**: Goal in, safety-screened, generated, reviewed and tournament-ranked hypotheses out.

**Independent test**: Integration run with recordings yields at least 10 ranked hypotheses, each with
a review and at least 3 matches (SC-001); a disallowed goal is refused (SC-007).

### Tests

- [ ] T022 [P] [US1] Contract tests for Generation, Reflection and Ranking I/O schemas in `tests/contract/test_agents_us1.py`
- [ ] T023 [P] [US1] Unit tests for the goal safety screen (refusal path, model refusal treated as failed screen) in `tests/unit/test_safety.py`
- [ ] T024 [P] [US1] Integration test: end-to-end run with `FakeModelProvider` in `tests/integration/test_us1_ranked_hypotheses.py`
- [ ] T025 [P] [US1] Contract tests for `goal new`, `run plan`, `run start`, `hypotheses list/show` output shapes in `tests/contract/test_cli_us1.py`

### Implementation

- [ ] T026 [P] [US1] Implement goal safety screen setting `ResearchGoal.safety_verdict` and `ResearchGoal.safety_reason` in `src/co_scientist/supervisor/safety.py` and `src/co_scientist/prompts/safety_screen.md`
- [ ] T027 [P] [US1] Implement web literature source (server-side web search/fetch → `SourceRecord`) in `src/co_scientist/providers/web_literature.py`
- [ ] T028 [US1] Implement Generation agent (literature exploration and simulated debate methods, fills `Hypothesis.provenance`, `Hypothesis.citations` from `SourceRecord` ids only) in `src/co_scientist/agents/generation.py` and `src/co_scientist/prompts/generation_*.md`
- [ ] T029 [US1] Implement Reflection agent (initial and full reviews; `Review.scores`, `Review.verdict`; `unsafe` sets `Hypothesis.status` to withheld) in `src/co_scientist/agents/reflection.py` and `src/co_scientist/prompts/reflection_*.md`
- [ ] T030 [US1] Implement Ranking agent (single-turn and debate formats; void on unparsable verdict per `TournamentMatch.winner_id`) in `src/co_scientist/agents/ranking.py` and `src/co_scientist/prompts/ranking_*.md`
- [ ] T031 [US1] Implement Supervisor: draft `RunConfiguration` from goal, worker pool, generate → review → rank scheduling, budget stop, `Run.status` transitions in `src/co_scientist/supervisor/supervisor.py`
- [ ] T032 [US1] Implement CLI commands `goal new`, `run plan`, `run edit`, `run start`, `hypotheses list`, `hypotheses show` per `contracts/cli.md` in `src/co_scientist/cli.py`
- [ ] T033 [US1] Record fixture responses for the US1 integration test in `tests/fixtures/recordings/us1/`

**Checkpoint**: MVP usable from the CLI.

---

## Phase 4: User Story 2 — Iterative improvement (P2)

**Goal**: Evolution, Proximity and Meta-review close the loop and produce a research overview.

**Independent test**: Multi-iteration integration run shows lineage, cluster-aware pairing, feedback
in later prompts, and an overview.

### Tests

- [ ] T034 [P] [US2] Contract tests for Proximity, Evolution and Meta-review I/O schemas in `tests/contract/test_agents_us2.py`
- [ ] T035 [P] [US2] Integration test: three-iteration run in `tests/integration/test_us2_evolution.py`

### Implementation

- [ ] T036 [P] [US2] Implement similarity backends (model-judged and TF-IDF) in `src/co_scientist/providers/similarity.py`
- [ ] T037 [US2] Implement Proximity agent producing `Cluster.member_ids` and `Cluster.duplicate_pairs` in `src/co_scientist/agents/proximity.py`
- [ ] T038 [US2] Implement Evolution agent (six strategies; parents recorded in `Provenance.parent_ids`) in `src/co_scientist/agents/evolution.py` and `src/co_scientist/prompts/evolution_*.md`
- [ ] T039 [US2] Implement Meta-review agent (`MetaReview.kind` feedback and overview, `MetaReview.directions`) in `src/co_scientist/agents/meta_review.py` and `src/co_scientist/prompts/meta_review_*.md`
- [ ] T040 [US2] Extend Supervisor: iterations, adaptive agent mix, feedback injection, convergence stop, overview on stop in `src/co_scientist/supervisor/supervisor.py`
- [ ] T041 [US2] Add Reflection deep-verification review kind in `src/co_scientist/agents/reflection.py`
- [ ] T042 [US2] Implement Markdown and JSON export with overview in `src/co_scientist/export.py` and `export` command in `src/co_scientist/cli.py`

---

## Phase 5: User Story 3 — Scientist steering (P3)

**Goal**: Scientist hypotheses, reviews and marks feed the loop; runs pause and resume.

**Independent test**: Pause, add hypothesis and review, resume; the hypothesis is rated and the
review reaches the meta-review; no finished task reruns (SC-006).

- [ ] T043 [P] [US3] Integration test for pause, steer and resume in `tests/integration/test_us3_steering.py`
- [ ] T044 [P] [US3] Contract tests for `hypotheses add`, `review add`, `hypotheses mark`, `run pause` in `tests/contract/test_cli_us3.py`
- [ ] T045 [US3] Support scientist-authored `Hypothesis.author` and `Review.reviewer`, and `Hypothesis.scientist_mark` effects on ranking in `src/co_scientist/supervisor/supervisor.py`
- [ ] T046 [US3] Implement pause/resume (re-queue `running` tasks, respect remaining budget) in `src/co_scientist/supervisor/supervisor.py` and `task_queue.py`
- [ ] T047 [US3] Implement CLI commands `hypotheses add`, `review add`, `hypotheses mark`, `run pause` in `src/co_scientist/cli.py`

---

## Phase 6: User Story 4 — Progress and cost (P4)

**Goal**: Live status and full audit of model calls.

**Independent test**: `status` mid-run shows leaderboard, budget and task counts; each call has a
`ModelCallRecord`.

- [ ] T048 [P] [US4] Integration test for status and budget stop in `tests/integration/test_us4_status.py`
- [ ] T049 [US4] Persist `ModelCallRecord` for every call (tokens, duration, `stop_reason`, cost estimate) in `src/co_scientist/providers/anthropic_provider.py` and `src/co_scientist/memory/sqlite_store.py`
- [ ] T050 [US4] Implement `status` command with leaderboard and budget view (rich) in `src/co_scientist/cli.py`

---

## Phase 7: Polish & Cross-Cutting

- [ ] T051 [P] Opt-in live smoke test against the real API in `tests/live/test_live_smoke.py`
- [ ] T052 [P] Curated disallowed-goal fixtures for SC-007 in `tests/fixtures/safety/`
- [ ] T053 [P] Prompt-version audit: every prompt file has a version header recorded in `Provenance.prompt_version`
- [ ] T054 Run `quickstart.md` scenarios and fix gaps
- [ ] T055 Draft an expert-evaluation protocol for SC-004 in `docs/evaluation.md`

---

## Dependencies & Execution Order

- Setup (Phase 1) → Foundational (Phase 2) → user stories.
- US1 depends only on Foundational. US2 builds on US1's agents and Supervisor. US3 and US4 depend on
  US1 and can proceed in parallel with US2.
- Within a phase: tests first (must fail), then records, then agents and services, then CLI.

## Parallel Example: Phase 2

```text
T005, T006, T007, T008, T009, T010   # all test files, in parallel
T011, T013, T014, T015, T017, T018, T020, T021   # independent modules, in parallel
```

## Implementation Strategy

1. **MVP**: Phases 1–3 (through T033). Stop and validate with quickstart Scenario 1 and Scenario 5.
2. **Loop**: Phase 4 adds the self-improvement loop; validate Scenario 2.
3. **Collaboration and visibility**: Phases 5 and 6; validate Scenarios 3 and 4.
4. **Polish**: Phase 7.
