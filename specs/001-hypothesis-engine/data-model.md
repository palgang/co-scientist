# Data Model: Co-Scientist Hypothesis Engine

Phase 1 output for [plan.md](./plan.md). All records are Pydantic models persisted in SQLite. IDs are
ULIDs (sortable by creation time). Every record has `created_at`; mutable records have `updated_at`.

## ResearchGoal

| Field | Type | Notes |
|---|---|---|
| id | str | |
| text | str | Required, non-empty |
| constraints | list[str] | Optional |
| preferences | list[str] | Optional, e.g. "favour low-cost experiments" |
| attachments | list[Attachment] | Reference documents supplied by the scientist |
| safety_verdict | enum: pending, allowed, refused | Set by the goal screen |
| safety_reason | str \| None | Required when refused |

## RunConfiguration

| Field | Type | Notes |
|---|---|---|
| goal_id | str | FK ResearchGoal |
| evaluation_criteria | list[str] | Derived by Supervisor; editable |
| budget | Budget | max_wall_clock_s, max_tokens, max_cost_usd, max_iterations (any subset, at least one) |
| concurrency | int | Default 8, min 1 |
| elo_initial | int | Default 1200 |
| elo_k | int | Default 32 |
| debate_top_k | int | Default 10 |
| convergence_window | int | Default 30 matches |
| hypotheses_per_iteration | int | Default 10, min 1 |
| min_matches_per_hypothesis | int | Default 3, min 1 |
| evolved_per_iteration | int | Default 3; evolved hypotheses added per iteration (0 disables evolution) |
| deep_verification_top_k | int | Default 3; top-ranked hypotheses that get a deep-verification review each iteration |
| default_model | str | Model profile name used by agents without an assignment |
| agent_models | dict[AgentName, AgentModelAssignment] | Per-agent override; see below |
| embedding_model | str \| None | Embedding profile for Proximity |
| similarity | enum: auto, embeddings, model_judged, tf_idf | How Proximity measures closeness; `auto` = embeddings when one is configured, else TF-IDF |
| literature_source | enum: builtin, scholarly_api, local_corpus, none | Plus source settings; default `scholarly_api` and source types, DOI checks and evidence strength per [specs/007](../007-credible-literature-sources/data-model.md) |

## ModelProfile

Loaded from `co-scientist.toml` (see [contracts/config.md](./contracts/config.md)); snapshotted into
the run so a resumed run uses the same models.

| Field | Type | Notes |
|---|---|---|
| name | str | Unique key, e.g. `opus`, `local-llama` |
| provider | enum: anthropic, openai_compatible, gemini | Adapter to use |
| model | str | Provider's model identifier |
| platform | enum: direct, bedrock, vertex \| None | anthropic only |
| base_url | str \| None | Required for on-prem `openai_compatible` endpoints |
| api_key_env | str \| None | Name of the env var holding the key; the key itself is never stored |
| kind | enum: chat, embedding | |
| capabilities | Capabilities | See below; adapter defaults, overridable per profile |
| pricing | Pricing \| None | input/output USD per 1M tokens; None = unknown (local models) |
| defaults | ModelSettings | effort, max_tokens, temperature (where the provider accepts it) |
| timeout_s | int | Default 600 |

**Capabilities**: `structured_output` (native_json_schema, json_mode, none), `tool_calling` (bool),
`builtin_web_search` (bool), `thinking_control` (effort, reasoning_effort, none), `context_window`
(int), `max_output_tokens` (int).

## AgentModelAssignment

| Field | Type | Notes |
|---|---|---|
| agent | AgentName | supervisor, safety, generation, reflection, ranking, proximity, evolution, meta_review |
| model | str | ModelProfile name |
| settings | ModelSettings | Overrides the profile's defaults, e.g. effort `high` for Generation |

Validation at run start: each agent's required capabilities (structured output; tool calling or a
retrieval fallback for Generation and Reflection) are satisfied directly or through a fallback,
otherwise the run is refused naming agent, model and capability (FR-025).

## Run

| Field | Type | Notes |
|---|---|---|
| id | str | |
| goal_id | str | |
| config | RunConfiguration | Snapshot at start |
| status | enum | See transitions below |
| iteration | int | Incremented after each meta-review |
| usage | BudgetUsage | tokens, cost, elapsed seconds |
| stop_reason | enum \| None | budget, converged, scientist, error |

Transitions: `draft → refused` (goal screen fails); `draft → running`; `running ⇄ paused`;
`running → stopped` (budget or scientist); `running → completed` (converged or max iterations);
`stopped|paused → running` (resume; after a stop on the run's own cost limit this
needs a higher limit, see [010](../010-raise-budget-on-resume/data-model.md)). Overview is produced on entering `stopped`
or `completed`.

## Hypothesis

| Field | Type | Notes |
|---|---|---|
| id | str | |
| run_id | str | |
| summary | str | One paragraph |
| rationale | str | Detailed reasoning |
| experiment | str | Proposed validation experiment |
| citations | list[str] | SourceRecord ids only (FR-020) |
| author | enum: agent, scientist | |
| status | enum | new → reviewed → ranked; new/reviewed/ranked → rejected (deep verification can reject a ranked hypothesis); any → withheld |
| elo | float \| None | Set when first ranked |
| matches_played | int | |
| cluster_id | str \| None | |
| scientist_mark | enum: none, preferred, rejected | |
| provenance | Provenance | |

**Provenance**: `agent` (AgentName), `method` (e.g. literature_exploration, debate, evolve:combine),
`parent_ids` (list[str]), `source_ids` (list[str]), `model_profile` (str), `provider` (str),
`model` (str), `prompt_version` (str), `task_id` (str).

## Review

| Field | Type | Notes |
|---|---|---|
| id | str | |
| hypothesis_id | str | |
| reviewer | enum: reflection, scientist | |
| kind | enum: initial, full, deep_verification, observation, simulation, tournament, scientist | |
| scores | dict[criterion, int 1–5] | correctness, novelty, quality, testability, safety |
| verdict | enum: pass, fail, unsafe | unsafe → hypothesis withheld |
| critique | str | |
| source_ids | list[str] | Evidence used |
| iteration | int \| None | Run iteration it was recorded in; scopes per-iteration feedback and deep verification |

An unsafe verdict is the authority, not the hypothesis status it causes. The status is set by a
`RunControl` the supervisor applies between loop passes, so for a moment a hypothesis with an
unsafe review is still `ranked`. Everything that could publish one — the meta-review's feedback
and overview, and the export — reads the reviews as well as the status, so that window cannot
leak (FR-021). Because prose cannot be filtered by id, the export drops whole any meta-review
written before the most recent withholding.

One set of withheld ids serves every path that could publish: the leaderboard, the clusters, the
scientist's own section and the reviews. A cluster label or a mark is as much of a leak as a
summary, so none of them is filtered by status alone.

Applying a rejection or a withholding also drops that hypothesis's queued tasks, so a removed
hypothesis stops buying model calls whose results are discarded. Claiming a task re-reads it
inside the write lock and gives up if it is no longer queued, so a cancellation that committed
first is honoured instead of being overwritten with `running`; the supervisor then releases the
budget it had reserved for that task. A task already running is not stopped; its result is
discarded when it returns.

An `unsafe` review and the control that withholds its hypothesis are written in one transaction.
Until the control is applied the hypothesis still carries its old status, and the tournament pool
goes by status, so a review committed on its own would leave a window in which a running
supervisor could schedule and pay for matches on it, and a process that died in that window would
leave the review stored with nothing to act on it. Reviews with any other verdict change no
status and need no control.

## TournamentMatch

| Field | Type | Notes |
|---|---|---|
| id | str | |
| run_id | str | |
| a_id, b_id | str | Distinct hypotheses |
| format | enum: single_turn, debate | |
| transcript | str | |
| winner_id | str \| None | None = void match |
| elo_before | (float, float) | |
| elo_after | (float, float) | Equal to before when void |
| iteration | int \| None | Run iteration the match was played in |

## Cluster

`id`, `run_id`, `member_ids` (list[str]), `label` (str), `duplicate_pairs` (list[tuple[str, str]]).
Each Proximity pass re-clusters the whole ranked pool and points every member's `cluster_id` at its
new cluster. The current clustering is the set of clusters referenced by ranked hypotheses; older
clusters are superseded and are ignored for duplicate flags, feedback, overviews and exports.

Three similarity backends feed the same single-link clustering: embeddings, model-judged pairwise
scoring, and TF-IDF. The capability check resolves which one a run uses and records it on the
Proximity agent's plan, so `models check` states it before a run starts.

Model-judged scoring exists because lexical overlap is a poor proxy for whether two hypotheses
propose the same mechanism, and not every deployment has an embedding endpoint. The model scores
every pair in one structured call, through the Proximity agent's own recorded caller, so those calls
are audited and counted against the budget like any other. The model never decides the groups: its
scores go through the same thresholds as any other backend, so a bad answer cannot produce a grouping
the thresholds would not. A pool larger than one prompt can carry, a provider failure, or an answer
that leaves pairs unscored all fall back to TF-IDF and say so in the run's notes — a missing pair
would otherwise read as "unrelated" and let a near-duplicate through. `auto` never resolves to
model-judged, so similarity costs model calls only when a configuration asks for it by name.

## MetaReview

`id`, `run_id`, `iteration`, `kind` (feedback, overview), `content` (str), `directions`
(list[ResearchDirection] for overviews: title, summary, hypothesis_ids, next_experiments).

## SourceRecord

`id`, `run_id`, `url`, `title`, `retrieved_at`, `excerpt`. Created only from tool results. Since specs/007 also `kind`, `retracted`, `doi`, `doi_check`, `retrieved_from` (see [specs/007 data-model.md](../007-credible-literature-sources/data-model.md)).

## AgentTask

| Field | Type | Notes |
|---|---|---|
| id | str | |
| run_id | str | |
| agent | AgentName | |
| payload | JSON | Agent-specific input reference |
| status | enum: queued, running, done, failed | running → queued on resume |
| attempts | int | Max 3 by default |
| error | str \| None | |

## RunControl

A scientist's request to a run. A run executes in one process while the scientist steers it from
another, so a change to a record the supervisor also writes (a hypothesis's status, a pause) is
recorded here instead of being written directly. The supervisor applies pending controls in order
at the top of its loop, within about a second, and stamps each `handled_at` with its `outcome`.
A run that is not executing applies them immediately, and drops a stale pause when it next starts.

A control must never be left pending on a run that will not execute again. Two processes share
one SQLite workspace, so reading the run's status and acting on that reading is not safe on its
own: the run can finish in between, and checking a second time only makes the window smaller.
Both sides therefore take the workspace's write lock for the sequence (`BEGIN IMMEDIATE`, via
`ContextMemory.transaction`). The scientist's writer decides and writes inside one transaction;
the run drains pending controls and transitions to its terminal status inside another. Exactly
one of the two commits first, and the other sees the result: either the drain applies the
control, or the writer finds a finished run and applies it itself. A pause closed by either path
records that it was ignored, since a finished run cannot pause. Adding a hypothesis is the same
sequence — check, write the hypothesis, queue its review — and takes the same lock, so a
hypothesis is never stranded on a run that has ended.

The overview is written outside that lock, because it calls a model and a transaction must not
be held across network I/O. Two things follow. A meta-review prompt is a snapshot, so a
hypothesis can be withheld while the model is writing; the agent re-reads the withheld set when
the call returns and throws the result away if it grew, because prose generated from a stale
snapshot cannot be filtered by id afterwards. And a hypothesis can be added during that same
window; when the run completes, the terminal transaction closes any hypothesis still awaiting
review, with a reason, rather than leaving it looking like a contender on a run that will never
execute again. A run that stops can be resumed, so its unreviewed hypotheses and their queued
reviews are kept (FR-014).

| Field | Type | Notes |
|---|---|---|
| id | str | |
| run_id | str | |
| action | enum: pause, mark, scientist_review | |
| payload | JSON | `hypothesis_id` + `mark`, or `review_id` |
| handled_at | datetime \| None | None while pending |
| outcome | str \| None | What the supervisor did, for the record |

## ModelCallRecord

`id`, `task_id`, `agent`, `model_profile`, `provider`, `model`, `endpoint_host`, `input_tokens`,
`output_tokens`, `cache_read_tokens`, `duration_ms`, `stop_reason`, `structured_output_mode`
(native or prompted), `estimated_cost_usd` (None when pricing is unknown), `error` (None on
success; set on a failed call, whose token counts stay zero and whose cost is therefore 0.0 when
the profile has pricing, and None only when pricing is unknown, so a failure is never counted as
a call of unknown price). `duration_ms` on a failed call covers that attempt alone, not the tool
execution of earlier turns. A task that spent nothing is also kept out of the per-agent spend
estimate: an estimate of zero reserves nothing, and the reservation is what stops concurrent tasks
jointly overshooting the budget (SC-005). Before an agent has produced any priced call, its cost
estimate is the default token estimate times the highest output price per token among the run's
profiles — the dearest profile, because reserving too little is what lets concurrent tasks
overshoot a cost-only budget, while reserving too much only delays a task. With no priced profile
the assumption stays zero and the token budget is the only guard. Never stores credentials.
