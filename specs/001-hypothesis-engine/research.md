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

## R3. Model providers and per-agent model configuration

- **Decision**: Every model call goes through a provider-neutral `ModelProvider` interface. Models
  are declared as named **model profiles** in a configuration file and assigned per agent, with a
  run-wide default. v1 ships three adapters:
  1. `anthropic`: the official `anthropic` SDK (Messages API) for Claude, also reaching Claude on
     Amazon Bedrock and Google Vertex AI through the SDK's platform clients. Default profile:
     `claude-opus-5-5` with adaptive thinking, per-agent `effort`, streaming, structured outputs,
     server-side web search, and refusal fallbacks.
  2. `openai_compatible`: the official `openai` SDK pointed at any OpenAI-compatible Chat
     Completions endpoint through `base_url`. One adapter covers OpenAI itself and the common
     on-premises servers (vLLM, SGLang, Ollama, LM Studio, llama.cpp server, Hugging Face TGI,
     LocalAI), so local models need no extra code.
  3. `gemini` (optional extra): the `google-genai` SDK.
  Each profile declares its **capabilities** (structured output mode, tool calling, built-in web
  search, context window, max output tokens, thinking or effort control) and optional **pricing**.
  At run start the Supervisor checks every agent's needs against its model's capabilities and either
  selects a fallback or refuses to start (FR-025).
- **Capability fallbacks**:
  - Structured output: use the provider's native JSON-schema mode when declared (Claude
    `output_config.format`, OpenAI `response_format` with `json_schema`, vLLM/SGLang guided
    decoding, Ollama `format`); otherwise put the schema in the prompt, then validate with Pydantic
    and make one repair attempt before counting the call as failed.
  - Literature tools: use the provider's built-in web search when declared; otherwise run a
    client-side tool loop over the configured `LiteratureSource` (R4). If the model has no tool
    calling at all, the agent does a retrieve-then-generate step: the Supervisor searches first and
    puts the results in the prompt.
  - Thinking and effort: mapped per adapter (Claude `effort`, OpenAI `reasoning_effort`, ignored
    where unsupported) and recorded so results stay comparable.
- **Rationale**: Igor asked for per-agent models across providers including on-premises ones. The
  OpenAI-compatible protocol is what nearly every local inference server speaks, so it gives the
  widest on-prem coverage for the least code. Declared capabilities keep agents provider-agnostic
  while still using the best feature a provider has.
- **Alternatives considered**: LiteLLM as the only provider layer (very broad coverage, but it hides
  provider-specific features such as Claude's structured outputs, effort and refusal handling, and
  adds a large dependency; it can be added later as a fourth adapter behind the same interface); a
  single hard-coded provider (rejected by the requirement); Claude Managed Agents (the Supervisor
  owns the loop and must run deterministically under test, and it would not cover other providers).

## R4. Literature grounding

- **Decision**: A `LiteratureSource` interface with three v1 implementations: (a) provider built-in
  web search and fetch, used when the agent's model declares it (for example Claude's server-side
  tools); (b) open scholarly APIs called from the client (Europe PMC and arXiv first), usable with
  any model; (c) a local corpus source that indexes a folder of papers (PDF or text) with BM25, for
  air-gapped on-premises deployments. The run configuration picks the source; on-prem-only runs use
  (c) or an internal search endpoint.
- **Rationale**: Built-in search is the least work when available, but local models do not have it,
  and fully on-prem runs must not send queries outside the network (FR-024).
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

- **Decision**: A `SimilarityBackend` interface with three backends: embeddings from a configured
  embedding profile (any OpenAI-compatible `/embeddings` endpoint, so local embedding models work)
  plus agglomerative clustering; model-judged pairwise similarity for small pools; and TF-IDF as the
  zero-dependency default and test backend.
- **Rationale**: Embeddings scale best, and making them a model profile keeps them configurable and
  on-prem capable like every other model.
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
