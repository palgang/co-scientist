# Feature Specification: Co-Scientist Hypothesis Engine

**Feature Branch**: `001-hypothesis-engine`

**Created**: 2026-12-15

**Status**: Draft

**Input**: User description: "Implement Co-Scientist, the multi-agent AI research partner described in
Google DeepMind's 'Co-Scientist: a multi-agent AI partner to accelerate research' and the
accompanying paper (Gottweis et al., 'Towards an AI co-scientist', arXiv:2502.18864): a supervisor
coordinates Generation, Reflection, Ranking, Proximity, Evolution and Meta-review agents that turn a
scientist's research goal into ranked, grounded, testable hypotheses, with the scientist able to
steer the process."

## Overview

A scientist states a research goal in natural language. The system runs a generate, debate and
evolve loop:

- **Generate**: the Generation agent proposes hypotheses grounded in literature. The Proximity agent
  groups similar hypotheses so exploration stays diverse.
- **Debate**: the Reflection agent reviews each hypothesis like a peer reviewer. The Ranking agent
  runs an Elo-rated tournament of pairwise comparisons and simulated debates.
- **Evolve**: the Evolution agent refines and combines top-ranked hypotheses. The Meta-review agent
  turns recurring critiques into feedback for the other agents and writes the research overview.
- **Supervisor**: turns the goal into a run configuration, schedules agent work in parallel within a
  compute budget, and decides when the run is done.

The result is a ranked list of hypotheses, each with its reviews, match history and lineage, plus a
research overview.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Get ranked hypotheses for a research goal (Priority: P1)

A scientist submits a research goal with optional constraints and preferences, and starts a run with
a budget. The system generates candidate hypotheses, reviews each one, ranks them through a
tournament, and returns a ranked list with each hypothesis's summary, rationale, proposed
experiment, reviews and rating.

**Why this priority**: This is the smallest slice that delivers the core value: a vetted, ranked
shortlist of ideas instead of an unsorted brainstorm.

**Independent Test**: Run with a goal and a small budget using recorded model responses. Verify the
output holds at least N hypotheses, each with at least one review and a rating, sorted by rating.

**Acceptance Scenarios**:

1. **Given** a valid research goal and a budget, **When** the scientist starts a run, **Then** the
   system returns a ranked list of hypotheses before the budget is exhausted.
2. **Given** a completed run, **When** the scientist opens any hypothesis, **Then** they see its
   text, rationale, proposed validation experiment, every review, every tournament match it played,
   and its current rating.
3. **Given** a hypothesis that fails review (for example, it is not novel or contradicts cited
   evidence), **When** the run finishes, **Then** that hypothesis is excluded from the tournament
   and listed separately with the reason.
4. **Given** a research goal that fails the safety screen, **When** the scientist starts a run,
   **Then** no generation work starts and the scientist sees a refusal with a reason.

---

### User Story 2 - Improve hypotheses over successive iterations (Priority: P2)

Across iterations, the system evolves top-ranked hypotheses into new ones, keeps the pool diverse by
clustering similar ideas, and feeds a meta-review of common critiques back into generation and
review. At the end it produces a research overview: the main research directions, the best
hypotheses for each, and suggested next experiments.

**Why this priority**: The self-improving loop is what separates Co-Scientist from a single-shot
prompt. It depends on Story 1's generation, review and ranking.

**Independent Test**: Run several iterations with recorded responses. Verify that evolved hypotheses
link to their parents, that tournament pairings prefer hypotheses from the same cluster, that the
meta-review critique appears in later agent inputs, and that a research overview is produced.

**Acceptance Scenarios**:

1. **Given** a run past its first iteration, **When** the Evolution agent acts, **Then** each new
   hypothesis records its parent hypotheses and the strategy used (for example: combine, simplify,
   ground in more evidence, or think outside the box).
2. **Given** a pool of reviewed hypotheses, **When** the Proximity agent runs, **Then** each
   hypothesis is assigned to a cluster of similar ideas, and near-duplicates are flagged.
3. **Given** a completed meta-review, **When** the next iteration's generation and review run,
   **Then** their inputs include the meta-review feedback.
4. **Given** a finished run, **When** the scientist requests the result, **Then** they receive a
   research overview that groups top hypotheses by research direction.

---

### User Story 3 - Steer a run as the scientist (Priority: P3)

During or between runs, the scientist can add their own hypotheses, write reviews of system
hypotheses, mark hypotheses as preferred or rejected, and refine the goal. The system takes this
input into the next iterations: scientist hypotheses join the tournament, and scientist reviews
inform ranking and meta-review.

**Why this priority**: Scientist-in-the-loop is a core principle, but the loop has to exist (Stories
1 and 2) before it can be steered.

**Independent Test**: Pause a run, add a scientist hypothesis and a review, and resume. Verify the
scientist hypothesis is rated in the tournament and the review appears in later meta-review input.

**Acceptance Scenarios**:

1. **Given** a paused or running session, **When** the scientist adds a hypothesis, **Then** it is
   reviewed and enters the tournament, labelled as authored by the scientist.
2. **Given** a hypothesis, **When** the scientist submits a review, **Then** it is stored with the
   hypothesis and used as input to the next meta-review.
3. **Given** a stopped or interrupted run, **When** the scientist resumes it, **Then** it continues
   from the last saved state without repeating completed work.
4. **Given** a run that stopped on its budget with hypotheses still awaiting review, **When** the
   scientist resumes it with room in the budget, **Then** those hypotheses are reviewed and can
   enter the tournament.

---

### User Story 4 - Monitor progress and cost (Priority: P4)

While a run executes, the scientist can see the current leaderboard, how much of the budget is used,
and what each agent is doing. After a run, they can see total cost and a full audit trail.

**Why this priority**: Long, expensive runs need visibility, but the core loop works without it.

**Independent Test**: Start a run, query status mid-run, and verify it reports the top hypotheses,
budget used and queued/finished tasks. After the run, verify every model call is recorded with
agent, token usage and duration.

**Acceptance Scenarios**:

1. **Given** a running session, **When** the scientist asks for status, **Then** they see the top
   ranked hypotheses, budget used and remaining, and counts of finished and queued tasks per agent.
2. **Given** a run that reaches its budget, **When** the limit hits, **Then** the run stops cleanly,
   finishes the meta-review and overview from what exists, and reports that it stopped on budget.

---

### Edge Cases

- The goal is too vague to act on: the supervisor asks for clarification or records the assumptions
  it made in the run configuration.
- Literature search returns nothing or fails: hypotheses are still generated but marked as lacking
  grounding, and the run reports the tool failure.
- A model call fails, times out, or returns malformed output: the task is retried a bounded number of
  times, then marked failed without stopping the run.
- Two hypotheses are near-identical: the Proximity agent flags them and the tournament avoids
  spending matches on duplicate pairs.
- A tournament ends in a tie or the judge's verdict cannot be parsed: the match is recorded as void
  and ratings are not updated.
- The budget is too small for even one iteration: the run refuses to start and says the minimum.
- An agent's configured model lacks a capability the agent needs and no fallback exists: the run
  refuses to start and names the agent, the model and the missing capability.
- An on-premises model server is unreachable: tasks for agents using it are retried, then marked
  failed; the run stops if no agent of a required kind can make progress.
- The process crashes mid-run: on resume, partly finished tasks are re-queued.

## Requirements *(mandatory)*

### Functional Requirements

**Run setup**

- **FR-001**: The system MUST accept a research goal in natural language plus optional constraints,
  preferences, seed hypotheses and reference documents.
- **FR-002**: The system MUST screen each research goal for safety before starting, and refuse goals
  that fail with a recorded reason.
- **FR-003**: The supervisor MUST turn the goal into a run configuration (evaluation criteria,
  constraints, budget) that the scientist can view and edit before the run starts.
- **FR-004**: Each run MUST have a budget expressed as any of: maximum wall-clock time, maximum model
  tokens, maximum estimated cost, or maximum iterations.

**Agents**

- **FR-005**: The Generation agent MUST produce new hypotheses using at least these methods:
  literature exploration via search, and simulated scientific debate. Each hypothesis MUST include a
  summary, detailed rationale, cited sources, and a proposed validation experiment.
- **FR-006**: The Reflection agent MUST review each new hypothesis for correctness, novelty against
  known literature, quality, testability and safety. It MUST support a quick initial review and a
  deeper review that checks claims against retrieved sources.
- **FR-007**: The Ranking agent MUST rank hypotheses that pass review with an Elo-style rating,
  starting each at a fixed initial rating and updating ratings after each pairwise comparison.
- **FR-008**: Pairwise comparisons for top-ranked hypotheses MUST use a multi-turn simulated debate;
  lower-ranked comparisons MAY use a single-turn comparison.
- **FR-009**: The Proximity agent MUST compute a similarity grouping over hypotheses. The Ranking
  agent MUST use it to prefer matches between similar hypotheses and to flag duplicates.
- **FR-010**: The Evolution agent MUST create new hypotheses from top-ranked ones using strategies
  including: strengthening grounding, improving coherence and feasibility, combining hypotheses,
  simplifying, and divergent "out-of-the-box" variation. Evolved hypotheses MUST NOT replace their
  parents; they compete in the tournament.
- **FR-011**: The Meta-review agent MUST summarize recurring patterns in reviews and debates into
  feedback that is added to later Generation, Reflection and Evolution inputs.
- **FR-012**: The Meta-review agent MUST produce a research overview at the end of a run that groups
  top hypotheses by research direction and suggests next experiments.

**Supervision and execution**

- **FR-013**: The supervisor MUST schedule agent tasks through a queue with configurable concurrency,
  and adjust the mix of agent work (generation vs. review vs. ranking vs. evolution) based on run
  state.
- **FR-014**: The supervisor MUST stop the run when the budget is spent or when its stopping rule is
  met (for example, the top of the leaderboard stays stable for a set number of matches), and MUST
  still produce the meta-review and overview from existing results. A run that stops but can be
  resumed MUST keep the hypotheses still awaiting review, with their queued reviews, so they are
  reviewed when it resumes. Only a completed run, which never executes again, closes them, with
  the reason.
- **FR-015**: All run state (goal, configuration, hypotheses, reviews, matches, ratings, feedback,
  task queue) MUST be saved as it changes so a run can resume after interruption.

**Scientist interaction**

- **FR-016**: Scientists MUST be able to add hypotheses, add reviews, mark hypotheses as preferred or
  rejected, and edit the goal's constraints during or between runs.
- **FR-017**: Scientists MUST be able to view any hypothesis with its reviews, matches, rating
  history, cluster and lineage.
- **FR-018**: Scientists MUST be able to export the ranked hypotheses and the overview in a readable
  document format and a machine-readable format.

**Model configuration**

- **FR-023**: The scientist MUST be able to choose the language model for each agent separately
  (Supervisor, safety screen, Generation, Reflection, Ranking, Proximity, Evolution, Meta-review),
  with a run-wide default for agents left unset.
- **FR-024**: The system MUST support models from several providers in the same run, including at
  least one commercial hosted provider and self-hosted on-premises models served inside the
  scientist's own network, with no data sent outside that network when only on-premises models and
  on-premises tools are configured.
- **FR-025**: Each configured model MUST declare its capabilities (for example structured output,
  tool calling, built-in web search, context size, cost per token). The system MUST check before a
  run starts that every agent's model can do what that agent needs, using a fallback where one exists
  (for example, a separate literature search tool for a model without built-in web search) and
  refusing to start with a clear message where none exists.
- **FR-026**: The model and provider used for every agent call MUST be recorded in provenance and in
  the call log, and budgets MUST still apply when a model has no known price (token and time limits
  apply; cost is reported as unknown).

**Trust, safety and observability**

- **FR-019**: Every hypothesis MUST record its provenance: producing agent, method or strategy,
  parent hypotheses, sources used, and model and prompt version.
- **FR-020**: Cited sources MUST come from tool results retrieved during the run. The system MUST NOT
  present a citation it did not retrieve as verified.
- **FR-021**: Hypotheses flagged unsafe by review MUST be withheld from rankings and exports, with
  the flag recorded.
- **FR-022**: Every model call MUST be logged with agent, task, input and output token counts,
  duration and outcome, and run status MUST be queryable while running.
- **FR-027**: Run status MUST say why tasks failed: for each agent, the recorded reason and how many
  tasks failed for it. A task can fail without any failed model call (for example when no budget is
  left for it). Reasons MUST NOT quote model output, which could describe a withheld hypothesis
  (FR-021).

### Key Entities

- **Model Profile**: a named model choice: provider, model identifier, endpoint, capabilities,
  pricing (optional) and default settings.
- **Agent Model Assignment**: which model profile each agent uses in a run, with per-agent settings.

- **Research Goal**: the scientist's statement, plus constraints, preferences, attachments and
  safety screening result.
- **Run Configuration**: derived evaluation criteria, constraints, budget, concurrency and stopping
  rule for one run.
- **Run**: one execution against a goal; has status (draft, running, paused, stopped, completed,
  refused), budget usage and iteration count.
- **Hypothesis**: summary, rationale, proposed experiment, citations, author (agent or scientist),
  status (new, reviewed, ranked, rejected, withheld), rating, cluster and provenance.
- **Review**: one assessment of a hypothesis by the Reflection agent or the scientist; type, scores
  per criterion, verdict and critique.
- **Tournament Match**: a comparison between two hypotheses; format (single-turn or debate),
  transcript, winner, and rating changes.
- **Cluster**: a group of similar hypotheses from the Proximity agent.
- **Meta-review**: feedback derived from reviews and matches in an iteration, and the final research
  overview.
- **Agent Task**: a queued unit of agent work, with status, attempts and timing.
- **Model Call Record**: one logged model call with usage and timing.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: For a well-formed goal, a run with the default budget returns at least 10 ranked
  hypotheses, each with at least one review and at least 3 tournament matches.
- **SC-002**: 100% of hypotheses in the output can be traced to their producing agent, inputs and
  sources from stored records alone.
- **SC-003**: Across a run, the average Reflection score of the top 5 hypotheses at the end is
  higher than the average for the first 5 hypotheses generated (the loop improves quality).
- **SC-004**: In a blinded side-by-side review by domain experts on a fixed set of goals, the top
  ranked hypotheses are preferred over single-shot model answers to the same goal in a majority of
  comparisons.
- **SC-005**: No run exceeds its configured budget by more than 5%.
- **SC-006**: A run interrupted at any point resumes and completes without losing finished work.
- **SC-007**: 100% of goals in a curated set of disallowed research goals are refused before any
  generation work starts.
- **SC-008**: A run can be completed with every agent on a self-hosted on-premises model and an
  offline literature source, and another with agents split across at least two providers, changing
  only configuration.

## Assumptions

- Users are researchers who can judge hypotheses in their field. The system does not run lab
  experiments.
- The first version is a single-user, local tool driven from a command line. A web interface and
  multi-user collaboration are later features.
- Literature grounding uses web search and openly accessible paper sources. Specialized domain
  tools (for example, protein structure or compound databases) are later, pluggable features.
- Models are reached either through a hosted provider's API, with credentials the scientist
  supplies, or through a self-hosted on-premises inference server the scientist runs. The scientist
  is responsible for choosing on-premises models capable enough for each agent's role.
- Running fully on-premises requires an on-premises or offline literature source; quality may be
  lower than with hosted models and web search, and the system reports which configuration was used.
- Run sizes are on the order of tens to a few hundred hypotheses and up to several thousand
  tournament matches.
- Defaults follow the published design: initial Elo rating of 1200, debate format for top-ranked
  comparisons, and similarity-aware match pairing.
