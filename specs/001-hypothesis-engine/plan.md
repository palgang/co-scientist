# Implementation Plan: Co-Scientist Hypothesis Engine

**Branch**: `001-hypothesis-engine` | **Date**: 2026-12-15 | **Spec**: [spec.md](./spec.md)

**Note**: This template is filled in by the `/speckit-plan` command; its definition describes the execution workflow.

## Summary

Build the Co-Scientist loop as a single Python package with a CLI. A Supervisor turns a research
goal into a run configuration and drives an asyncio worker pool over a persisted task queue. Six
agents (Generation, Reflection, Ranking, Proximity, Evolution, Meta-review) are stateless units with
typed inputs and outputs; they read and write a SQLite-backed context memory. Model calls go through
a provider-neutral interface. Models are named profiles in a `co-scientist.toml` file and are assigned
per agent; adapters cover Anthropic Claude (the default, Claude Opus 5.5), any OpenAI-compatible
endpoint (OpenAI and on-premises servers such as vLLM, Ollama, LM Studio, llama.cpp, TGI), and
optionally Gemini. A capability check at run start picks fallbacks (prompted JSON, client-side
literature tools) for models that lack a feature. Tests run offline against a replaying fake provider.
Research decisions are in [research.md](./research.md).

## Technical Context

**Language/Version**: Python 3.12

**Primary Dependencies**: `anthropic` (Claude adapter), `openai` (OpenAI-compatible adapter for
hosted and on-premises servers), `google-genai` (optional `gemini` extra), `httpx` (scholarly APIs),
`pydantic` v2 (records, I/O schemas, config), `typer` (CLI), `rich` (status display), `scikit-learn`
(TF-IDF and clustering), `rank-bm25` and `pypdf` (local literature corpus)

**Storage**: SQLite (stdlib `sqlite3`, WAL mode), one file per workspace; prompts as versioned
Markdown files under `src/co_scientist/prompts/`; model profiles and agent assignments in
`co-scientist.toml` (stdlib `tomllib`), see [contracts/config.md](./contracts/config.md)

**Testing**: pytest, pytest-asyncio, a replaying `FakeModelProvider`; ruff; mypy (strict on
`co_scientist`)

**Target Platform**: Linux and macOS, local single-user

**Project Type**: Library plus CLI

**Performance Goals**: Run at least 8 agent tasks concurrently (configurable); a default run (about
30 hypotheses, about 300 matches) finishes within the configured wall-clock budget, default 2 hours

**Constraints**: Budget overrun at most 5% (SC-005); every state change persisted before the next
task starts; offline deterministic test suite; no secrets in logs or the database; an on-prem-only
configuration makes no network calls outside the configured endpoints (FR-024)

**Scale/Scope**: Tens to a few hundred hypotheses and up to several thousand matches per run

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | How the plan complies | Status |
|---|---|---|
| I. Scientist in the loop | Run config is shown for edit before start (FR-003); CLI commands to add hypotheses and reviews, pause and resume (FR-016); outputs labelled unverified; no external side effects. | Pass |
| II. Grounded and traceable | `Provenance` record on every hypothesis; citations only from tool results captured in `SourceRecord`; every review, match and model call persisted. | Pass |
| III. Safety | Goal screen gate before any task is queued; safety criterion in every Reflection review; refusals treated as failed screens; no dev flag disables the screens. | Pass |
| IV. Modularity | Agents depend only on `ContextMemory` and `ModelProvider` interfaces and declare the capabilities they need; provider adapters are swappable per agent through config; agents never call each other; prompts versioned as files. | Pass |
| V. Test-first, deterministic | Contract tests per agent schema; Elo and pairing as pure functions with unit tests; live tests opt-in. Tasks list tests before implementation. | Pass |
| VI. Observable, budgeted | `BudgetTracker` checked before each task; `ModelCallRecord` per call; `co-scientist status`; resumable queue. | Pass |
| VII. Simplicity | One package, SQLite, asyncio, CLI. No services or external queues. | Pass |

Post-design re-check (after Phase 1, including multi-provider support): still Pass. Three provider
adapters are justified by FR-023 to FR-026 (each is one file behind one interface), so no Complexity
Tracking entry is needed.

## Project Structure

### Documentation (this feature)

```text
specs/001-hypothesis-engine/
├── plan.md              # This file
├── research.md          # Phase 0 decisions
├── data-model.md        # Phase 1 entities and state transitions
├── quickstart.md        # Phase 1 validation guide
├── contracts/
│   ├── cli.md           # CLI commands and outputs
│   ├── config.md        # Model profiles and per-agent assignment (co-scientist.toml)
│   └── agents.md        # Agent input/output contracts and provider interface
├── checklists/
│   └── requirements.md  # Spec quality checklist
└── tasks.md             # Phase 2 output (/speckit-tasks)
```

### Source Code (repository root)

```text
pyproject.toml
src/co_scientist/
├── __init__.py
├── config.py                # Load co-scientist.toml: model profiles, agent assignments, defaults
├── models/                  # Pydantic records (see data-model.md)
│   ├── goal.py
│   ├── hypothesis.py
│   ├── review.py
│   ├── tournament.py
│   ├── run.py
│   └── telemetry.py
├── memory/                  # Context memory
│   ├── store.py             # ContextMemory interface
│   ├── sqlite_store.py      # SQLite implementation + migrations
│   └── schema.sql
├── providers/
│   ├── base.py              # ModelProvider, Capabilities, LiteratureSource, SimilarityBackend
│   ├── registry.py          # build providers from profiles, capability check, fallbacks
│   ├── structured.py        # native vs prompted JSON output + validation/repair
│   ├── tool_loop.py         # provider-neutral client-side tool calling loop
│   ├── anthropic_provider.py
│   ├── openai_compatible.py # OpenAI + vLLM/Ollama/LM Studio/llama.cpp/TGI
│   ├── gemini_provider.py   # optional extra
│   └── fake.py              # replaying fake for tests
├── literature/
│   ├── builtin_search.py    # provider built-in web search/fetch
│   ├── scholarly_api.py     # Europe PMC, arXiv
│   └── local_corpus.py      # BM25 over a local folder (air-gapped)
├── similarity.py            # embedding, model-judged and TF-IDF backends
├── agents/
│   ├── base.py              # Agent protocol, prompt loading
│   ├── generation.py
│   ├── reflection.py
│   ├── ranking.py
│   ├── proximity.py
│   ├── evolution.py
│   └── meta_review.py
├── ranking/
│   ├── elo.py               # pure Elo math
│   └── pairing.py           # match selection, convergence check
├── supervisor/
│   ├── supervisor.py        # plan run, schedule, stop rule
│   ├── task_queue.py        # persisted queue, retries
│   ├── budget.py            # BudgetTracker
│   └── safety.py            # goal screen
├── prompts/                 # versioned prompt templates (*.md)
├── export.py                # Markdown + JSON export
└── cli.py                   # Typer app

tests/
├── unit/                    # elo, pairing, budget, queue, store
├── contract/                # agent I/O schemas, provider interface, CLI output shapes
├── integration/             # end-to-end runs with FakeModelProvider; mixed-provider configs
│                            # against local stub HTTP servers (OpenAI-compatible, Anthropic)
├── fixtures/recordings/     # recorded model responses
└── live/                    # opt-in tests against the real API
```

**Structure Decision**: Single project (library plus CLI) in `src/co_scientist`, tests in `tests/`
split by unit, contract, integration and live, as required by Principles V and VII.

## Complexity Tracking

No constitution violations to justify.
