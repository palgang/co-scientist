# Contract: Agents and Provider Interfaces

Agents are stateless. Each exposes `async def run(task: AgentTask, ctx: AgentContext) -> AgentResult`,
where `AgentContext` gives read access to `ContextMemory`, a `ModelProvider`, optional
`LiteratureSource` and `SimilarityBackend`, the run configuration, and the latest meta-review
feedback. Agents return records; only the Supervisor writes them to memory and queues follow-up
tasks. Agents never call each other.

## Agent contracts

| Agent | Input (task payload) | Output (`AgentResult`) | Follow-up queued by Supervisor |
|---|---|---|---|
| Generation | `method` (literature_exploration, debate, assumptions, expansion), count | `list[Hypothesis]`, `list[SourceRecord]` | Reflection initial review per hypothesis |
| Reflection | `hypothesis_id`, `kind` | `Review` | Full/deep review if initial passes; mark ranked-eligible on pass |
| Ranking | `a_id`, `b_id`, `format` | `TournamentMatch` (winner or void) | Elo update (pure function) |
| Proximity | `hypothesis_ids` | `list[Cluster]` | Pairing uses clusters |
| Evolution | `parent_ids`, `strategy` (grounding, coherence, inspiration, combination, simplification, out_of_box) | `list[Hypothesis]` with parents in provenance | Reflection initial review |
| Meta-review | `iteration`, `kind` (feedback, overview) | `MetaReview` | Feedback injected into later contexts |

Every agent output is validated against its Pydantic schema; a validation failure counts as a failed
attempt. Each hypothesis-producing output MUST fill `Provenance`.

## Agent capability needs

| Agent | Needs | Fallback when the model lacks it |
|---|---|---|
| all | structured output | prompted JSON + validation + one repair attempt |
| Generation, Reflection (full/deep) | literature tool use | client-side tool loop over `LiteratureSource`; with no tool calling, retrieve-then-generate. Since specs/007 the default source is `scholarly_api`, with built-in web search added at run time when a scholarly search finds nothing |
| Ranking (debate) | multi-turn context ≥ 32k tokens | single-turn comparison, recorded as such |
| Proximity | embeddings (optional) | TF-IDF; `agents.similarity = "model_judged"` scores pairs with the agent's own model instead, falling back to TF-IDF for a large pool or a failed answer |

## ModelProvider

One adapter per provider (`anthropic`, `openai_compatible`, `gemini`), each built from a
`ModelProfile`. Agents receive the provider already resolved for them and never see provider
specifics.

```text
capabilities: Capabilities           # declared by the profile

async generate(
    agent: AgentName,
    system: str,
    messages: list[Message],          # provider-neutral messages
    output_schema: type[BaseModel] | None,
    tools: list[ToolSpec],            # neutral specs; built-in search mapped where declared
    settings: ModelSettings,          # effort, max_tokens, temperature
) -> ModelResponse                    # parsed output, tool calls, sources, usage, stop_reason

async embed(texts: list[str]) -> list[list[float]]   # embedding profiles only
```

- Adapters translate neutral messages, tools and settings to the provider's API and back, and map
  provider stop reasons to a neutral set: `end`, `max_tokens`, `tool_use`, `refusal`, `error`.
- `refusal` is surfaced, never retried around, whatever the provider.
- Settings a provider does not support (for example effort on a local model) are dropped and the
  drop is recorded in the call log.
- Usage is reported for `ModelCallRecord` and `BudgetTracker`.
- The same contract test suite runs against every adapter, using local stub HTTP servers that
  speak the Anthropic and OpenAI-compatible protocols.
- `FakeModelProvider` replays recordings keyed by (agent, prompt version, hash of inputs) and fails
  loudly on a missing recording.

## LiteratureSource

`async search(query: str, limit: int) -> list[SourceRecord]` and
`async fetch(url: str) -> SourceRecord`.

## SimilarityBackend

`async cluster(hypotheses: list[Hypothesis]) -> list[Cluster]`.

## Pure ranking functions

- `expected(r_a, r_b) -> float` and `update(r_a, r_b, winner, k) -> (float, float)`.
- `select_pairs(pool, clusters, ratings, matches_played, top_k, n) -> list[Pair]`: prefer same-cluster
  pairs and under-played hypotheses, skip flagged duplicates, never pair a hypothesis with itself.
- `converged(history, top_k, window) -> bool`.
