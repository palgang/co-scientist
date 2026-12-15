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
| agent_models | dict[AgentName, ModelSettings] | model id + effort per agent |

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
`stopped|paused → running` (resume, if budget remains). Overview is produced on entering `stopped`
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
| status | enum | new → reviewed → ranked; new/reviewed → rejected; any → withheld |
| elo | float \| None | Set when first ranked |
| matches_played | int | |
| cluster_id | str \| None | |
| scientist_mark | enum: none, preferred, rejected | |
| provenance | Provenance | |

**Provenance**: `agent` (AgentName), `method` (e.g. literature_exploration, debate, evolve:combine),
`parent_ids` (list[str]), `source_ids` (list[str]), `model` (str), `prompt_version` (str),
`task_id` (str).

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

## Cluster

`id`, `run_id`, `member_ids` (list[str]), `label` (str), `duplicate_pairs` (list[tuple[str, str]]).

## MetaReview

`id`, `run_id`, `iteration`, `kind` (feedback, overview), `content` (str), `directions`
(list[ResearchDirection] for overviews: title, summary, hypothesis_ids, next_experiments).

## SourceRecord

`id`, `run_id`, `url`, `title`, `retrieved_at`, `excerpt`. Created only from tool results.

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

## ModelCallRecord

`id`, `task_id`, `agent`, `model`, `input_tokens`, `output_tokens`, `cache_read_tokens`,
`duration_ms`, `stop_reason`, `estimated_cost_usd`. Never stores credentials.
