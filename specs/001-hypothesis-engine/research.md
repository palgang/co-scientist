# Research: Co-Scientist Hypothesis Engine

Phase 0 output for [plan.md](./plan.md). Each entry records a decision, why, and what else was
considered.

## R1. Source design

- **Decision**: Follow the architecture in the DeepMind blog post and the paper
  "Towards an AI co-scientist" (Gottweis et al., arXiv:2502.18864): six specialized agents
  (Generation, Reflection, Ranking, Proximity, Evolution, Meta-review) coordinated by a Supervisor
  through an asynchronous task queue, with a shared context memory for state.
- **Rationale**: This is the design the project sets out to reproduce; the paper gives enough detail
  on agent roles, review types, evolution strategies and the Elo tournament to implement it.
- **Alternatives considered**: A single-agent loop with self-critique (much simpler, but loses the
  tournament and diversity mechanisms the design depends on).

## R2. Language and packaging

- **Decision**: Python 3.12, packaged with `uv`, `src/` layout, single package `co_scientist`.
- **Rationale**: Best ecosystem for LLM SDKs, scientific tooling and literature APIs; matches the
  constitution's Technical Constraints.
- **Alternatives considered**: TypeScript (good SDK support, weaker scientific ecosystem).

## R3. Model provider and calling pattern

- **Decision**: Anthropic Claude through the official `anthropic` Python SDK, Messages API. Default
  model `claude-opus-5-5` for every agent, configurable per agent. Adaptive thinking (the model's
  default), `output_config.effort` set per agent (for example `high` for Generation, Reflection deep
  review and debates; `medium` for quick reviews and single-turn matches). Streaming with
  `get_final_message()` for long outputs. Structured outputs (`output_config.format`) to get typed
  JSON from each agent. Server-side refusal fallbacks enabled.
- **Rationale**: The orchestration is code-driven (the Supervisor owns the loop and the queue), so
  plain Messages API calls fit better than a hosted agent runtime. Structured outputs remove brittle
  parsing. Per-agent model and effort settings are the main cost levers.
- **Alternatives considered**: Claude Managed Agents (hosts the loop, but this design's loop is the
  Supervisor itself and must run deterministically under test); a multi-provider wrapper such as
  LiteLLM (deferred; the provider interface allows adding one later).

## R4. Literature grounding

- **Decision**: Use the model's server-side web search and web fetch tools for literature
  exploration and claim checking in v1, behind a `LiteratureSource` interface. Optionally add direct
  open APIs (for example Europe PMC, arXiv, Semantic Scholar) as further implementations.
- **Rationale**: Server-side search needs no extra keys and returns citable URLs; the interface keeps
  room for open scholarly APIs that give structured metadata.
- **Alternatives considered**: Building a local paper index with embeddings (heavier, deferred).

## R5. Persistence ("context memory")

- **Decision**: SQLite via the standard library `sqlite3`, one database file per workspace, with
  typed records defined as Pydantic models and a schema version table. Every state change is written
  immediately (write-ahead logging on).
- **Rationale**: Meets resumability and audit needs with zero infrastructure (Principle VII).
- **Alternatives considered**: JSON files per run (simple, but awkward for queries and concurrent
  writes); Postgres (unnecessary for a single-user tool).

## R6. Concurrency

- **Decision**: `asyncio` with a bounded worker pool pulling from a persisted task queue owned by the
  Supervisor. Concurrency is a run setting.
- **Rationale**: Agent work is I/O bound (model calls); asyncio gives parallelism without processes.
- **Alternatives considered**: Celery or Ray (needless infrastructure for v1).

## R7. Tournament and Elo

- **Decision**: Standard Elo with initial rating 1200 and K-factor 32 (configurable). Pairing prefers
  hypotheses in the same Proximity cluster and newer hypotheses with few matches; top-k (default 10)
  comparisons use multi-turn debate, others single-turn. Convergence: the top-k set is unchanged for
  M consecutive matches (default 30).
- **Rationale**: Matches the published design; constants are configurable and covered by pure unit
  tests.
- **Alternatives considered**: Bradley-Terry or TrueSkill (better statistics, less faithful to the
  source; can be swapped in later behind the rating interface).

## R8. Proximity

- **Decision**: Ask the model to produce a pairwise similarity judgement for small pools, and use
  text embeddings plus agglomerative clustering once the pool grows, behind a `SimilarityBackend`
  interface. v1 ships the model-judged backend plus a simple lexical (TF-IDF) backend for tests.
- **Rationale**: Avoids an extra embedding provider dependency in v1 while staying swappable.
- **Alternatives considered**: Mandatory embedding service (extra dependency and keys).

## R9. Safety screening

- **Decision**: Two gates: a goal screen before the run (model-based classifier prompt with a
  refusal list and logged verdict), and a per-hypothesis safety criterion in Reflection. Model-level
  refusals (`stop_reason == "refusal"`) are treated as a failed screen, not retried around.
- **Rationale**: Principle III; mirrors the blog's description of goal-level classifiers.
- **Alternatives considered**: Keyword lists only (too easy to evade and too many false positives).

## R10. Interface

- **Decision**: A CLI (`co-scientist`) built with Typer, plus Markdown and JSON exports. A web UI is
  a later feature.
- **Rationale**: Smallest useful interface; the spec's Assumptions limit v1 to single-user local use.

## R11. Testing

- **Decision**: pytest with pytest-asyncio; a `FakeModelProvider` that replays recorded responses
  keyed by prompt hash; contract tests for agent I/O schemas; live-model tests marked `@pytest.mark.live`
  and skipped by default. Ruff for lint and format, mypy for types.
- **Rationale**: Principle V requires an offline, deterministic suite.
