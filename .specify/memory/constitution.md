# Co-Scientist Constitution

Co-Scientist is an open implementation of a multi-agent AI research partner: a supervisor coordinates
specialized agents (Generation, Reflection, Ranking, Proximity, Evolution, Meta-review) that generate,
debate, rank and evolve research hypotheses for a scientist-supplied research goal. These principles
govern every specification, plan and change in this repository.

## Core Principles

### I. Scientist in the Loop (NON-NEGOTIABLE)

The system is a collaborator, never an autonomous decision maker.

- The scientist owns the research goal. Every run MUST start from an explicit, human-authored goal and
  MUST let the scientist add constraints, preferences, seed ideas and reviews during the run.
- Outputs are proposals for human review. The system MUST NOT claim experimental validation it has
  not received, and MUST label all hypotheses as unverified until a human records otherwise.
- Any action with effects outside the run (sending messages, ordering materials, writing to external
  systems) is out of scope unless a future spec adds it behind explicit human approval.

Rationale: the value of Co-Scientist is accelerating a scientist's reasoning, not replacing their
judgment or accountability.

### II. Grounded and Traceable Outputs

- Every hypothesis MUST carry its provenance: which agent produced it, from which inputs (parent
  hypotheses, literature, scientist feedback), and under which prompt version and model.
- Claims that cite literature or data MUST reference retrievable sources; the system MUST NOT
  fabricate citations. Unverifiable claims MUST be marked as such by the Reflection agent.
- Every tournament match, review and evolution step MUST be persisted so a final ranking can be
  reconstructed and audited from stored records alone.

Rationale: a hypothesis a scientist cannot trace back is a hypothesis they cannot trust.

### III. Safety and Responsible Use

- Research goals MUST pass a safety screen before any generation work starts; goals that seek
  meaningful uplift toward chemical, biological, radiological, nuclear or cyber harm MUST be refused
  and logged.
- Generated hypotheses MUST also be screened, and unsafe ones withheld from output.
- Safety checks MUST NOT be bypassable through configuration flags intended for development.

Rationale: a system built to accelerate science must not accelerate harm.

### IV. Agent Modularity Behind Explicit Contracts

- Each agent MUST be an independently testable unit with a typed input/output contract; agents
  communicate only through the supervisor's task queue and the shared context memory, never by
  calling each other directly.
- LLM providers, search tools and domain tools (e.g. literature search, protein databases) MUST sit
  behind interfaces so they can be swapped or faked in tests.
- Prompts are versioned artifacts stored in the repository, not inline string literals scattered
  through code.

Rationale: the agent roster and the underlying models will change; contracts keep change local.

### V. Test-First, Deterministic by Default

- New behaviour MUST start with a failing test. Contract tests cover every agent interface and every
  persisted record schema.
- The full test suite MUST run offline and deterministically using recorded or fake model responses;
  tests that call live models are opt-in and marked as such.
- Ranking and tournament logic (Elo updates, pairing, convergence) MUST be covered by pure unit tests
  independent of any model.

Rationale: LLM output is stochastic; the scaffolding around it must not be.

### VI. Observable and Budgeted Compute

- Test-time compute is the core lever of the system, so it MUST be explicit: every run has a
  configurable budget (wall-clock, tokens and/or cost) and the supervisor MUST stop gracefully when
  it is exhausted, leaving a usable result.
- Every model call MUST be logged with agent, task, token usage and latency; runs MUST expose
  progress (current Elo leaderboard, tasks done/queued) while executing.
- Runs MUST be resumable from persisted state after an interruption.

Rationale: scientists need to know what a run costs and what it is doing, and long runs fail.

### VII. Simplicity First

- Start with the smallest design that satisfies the spec: a single Python package, a local file or
  SQLite store, a CLI. New services, queues or frameworks require a justification recorded in the
  plan's Complexity Tracking table.
- No speculative abstraction: an interface is added when a second implementation or a test fake
  needs it.

Rationale: the hard part of this project is the science loop, not the infrastructure.

## Technical Constraints

- Language: Python 3.12+ with type hints checked by a static type checker; packaging via `uv`.
- Models are configuration, not code. Each agent's model (provider, model ID and settings) MUST be
  selectable independently, and the system MUST support several providers, including self-hosted
  on-premises models, behind one provider interface. Anthropic Claude via the official `anthropic`
  SDK is the default; no agent may depend on a capability that only one provider offers without a
  fallback that works on the others.
- Secrets (API keys) come from the environment or the provider's standard credential chain and MUST
  never be committed, logged or written to run records.
- Persisted run state uses versioned schemas; a schema change ships with a migration or a documented
  incompatibility.

## Development Workflow

- All work that changes application behaviour follows Spec Kit: `/speckit-specify` → (optional
  `/speckit-clarify`) → `/speckit-plan` → `/speckit-tasks` → (optional `/speckit-analyze`) →
  `/speckit-implement`. Specs live in `specs/NNN-feature-name/`.
- A plan MUST pass the Constitution Check gate before implementation; violations are either fixed or
  justified in Complexity Tracking.
- Every change lands through a pull request that passes lint, type check and the offline test
  suite. A pull request that changes application behaviour MUST link its spec. A pull request
  that leaves application behaviour unchanged (CI, tooling, documentation) needs no spec and MUST
  say so in its description.
- Reviewers verify constitution compliance, with particular attention to Principles I, II and III.

## Governance

- This constitution supersedes other conventions in the repository. Where a spec or plan conflicts
  with it, the constitution wins until it is amended.
- Amendments are made through a pull request that edits this file via `/speckit-constitution`,
  states the rationale, and updates any affected templates or specs.
- Versioning follows semantic versioning: MAJOR for removing or redefining a principle, MINOR for
  adding a principle or materially expanding guidance, PATCH for clarifications.
- Compliance is reviewed at every plan (Constitution Check) and every pull request review.

**Version**: 1.1.1 | **Ratified**: 2026-12-15 | **Last Amended**: 2026-12-19
