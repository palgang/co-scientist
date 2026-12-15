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

## ModelProvider

```text
async generate(
    agent: AgentName,
    system: str,
    messages: list[Message],
    output_schema: type[BaseModel] | None,
    tools: list[ToolSpec],          # e.g. web_search, web_fetch
    settings: ModelSettings,        # model id, effort, max_tokens
) -> ModelResponse                  # parsed output, sources, usage, stop_reason
```

- `stop_reason == "refusal"` is surfaced, never retried around.
- Usage is reported for `ModelCallRecord` and `BudgetTracker`.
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
