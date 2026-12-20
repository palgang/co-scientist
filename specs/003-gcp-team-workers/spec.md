# Feature Specification: Team Deployment on GCP (EU) with Scale-to-Zero Resumable Workers

**Feature Branch**: `claude/project-thread-bgzfcd`

**Created**: 2026-12-20

**Status**: Draft

**Input**: GitHub issue #25 (workstream B of epic #23): "Run Co-Scientist for a team on GCP (EU) with
scale-to-zero resumable workers." Decisions from the epic's discussion: team use, runs of several
hours, EU, a monthly spend ceiling in the low double digits, a GCP-managed model gateway
(workstream A, `specs/002-vertex-model-gateway/`), and a rich web UI built on this workstream's API
(workstream C, `specs/004-web-ui/`).

## Context

Today Co-Scientist is a CLI over a local SQLite workspace on one machine. A team wants to share it
without anyone running a server: members sign in, start runs that last hours, and come back later.
Because the budget is small, nothing may be billed for compute while no run is active, and model
spend must be capped for the whole team. This workstream delivers the hosted API, the run workers,
persistence, sign-in, budgets, and repeatable deployment and teardown. It exposes everything the CLI
flow can do, so that workstream C can build the UI on it.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Start a long run that survives interruptions (Priority: P1)

A team member signs in, submits a research goal with a budget, and starts a run. The run continues
in the cloud for hours after they close their laptop. If the worker is restarted or reaches its
maximum execution time, the run continues from where it stopped without redoing completed work.

**Why this priority**: Hosted, unattended, multi-hour runs are the reason to deploy at all.

**Independent Test**: Through the API, start a run with a fake model provider, stop the worker in the
middle of a task, and let a new worker pick it up. Check that completed tasks are not repeated, the
interrupted task is retried, and the run finishes with the same kinds of records as an uninterrupted
run.

**Acceptance Scenarios**:

1. **Given** a signed-in member, **When** they submit a goal and start a run, **Then** the goal passes
   the safety screen inside the worker before any generation, and the run starts without the member
   keeping a connection open.
2. **Given** a run in progress, **When** its worker is stopped (restart, crash or execution time limit),
   **Then** a new worker resumes it from persisted state, completed tasks are not repeated, and at most
   the tasks in flight are retried.
3. **Given** a run longer than the worker's maximum execution time, **When** the limit is reached,
   **Then** the run continues in a new worker execution automatically, with no action from the member.
4. **Given** a run whose worker keeps failing, **When** a configured number of consecutive resumes
   fail, **Then** the run is marked failed with the reason, and its results so far stay viewable.

---

### User Story 2 - Only team members get in, and runs have owners (Priority: P1)

Only people the administrator has admitted can reach the deployment. Each run belongs to the member
who started it. All members can see each other's runs, but only the owner or an administrator can
change, stop or delete one.

**Why this priority**: Anyone who can start a run spends the team's model budget, and goals may be
unpublished research.

**Independent Test**: Call every API operation without credentials, with a non-admitted account, as
a member who does not own the run, as the owner and as an administrator; compare each result with
the documented access table.

**Acceptance Scenarios**:

1. **Given** no sign-in, **When** anyone requests any page or API operation, **Then** it is refused.
2. **Given** an account not on the team list, **When** it signs in, **Then** it is refused and nothing
   is created for it.
3. **Given** a member who does not own a run, **When** they view it, **Then** they can; **When** they
   try to steer, stop or delete it, **Then** they are refused.
4. **Given** an administrator, **When** they manage the team list, the default budget or the team
   cap, **Then** the change takes effect and is recorded with who made it.

---

### User Story 3 - Nobody pays for idle compute, and spend has a ceiling (Priority: P1)

The team's monthly budget is small. When no run is active, no compute is billed. Every run has a
budget, and a team-wide monthly cap stops new spending when the month's total is reached.

**Why this priority**: The budget ceiling is a hard constraint of the epic.

**Independent Test**: Inspect the deployment definition: no component has a minimum running instance.
List every at-rest cost with a monthly estimate and check the sum is below the ceiling. With a fake
provider and a low cap, start runs until the cap is reached and check later runs are refused and the
running one stops gracefully.

**Acceptance Scenarios**:

1. **Given** no active run, **When** the deployment is idle for a day, **Then** no compute is billed;
   only the listed at-rest items (storage, image registry, secrets, any fixed-fee component) cost
   anything, and their documented monthly estimate is below the ceiling.
2. **Given** a member starts a run without a budget, **When** it starts, **Then** the deployment's
   default budget applies.
3. **Given** a run reaches its budget, **When** the supervisor notices, **Then** it stops gracefully and
   still produces the meta-review and overview from existing results (FR-014).
4. **Given** the team's spend this month reaches the cap, **When** a member starts a run, **Then** it is
   refused with the cap and the month's spend shown; running runs stop gracefully as in scenario 3.
5. **Given** calls whose cost is unknown, **When** spend is totalled, **Then** they are counted as
   unpriced, shown separately, and token and time budgets still apply.

---

### User Story 4 - Steer, inspect and export through the API (Priority: P2)

Everything the scientist-facing CLI flow offers is available through the API: steering (constraints,
reviews, own hypotheses, preferences), live progress (leaderboard, tasks done and queued, spend),
hypothesis detail with reviews, matches and provenance, tournament records, and export.

**Why this priority**: Workstream C's UI is built on these operations; without them the deployment
is only a remote runner.

**Independent Test**: Contract tests call each API operation against a seeded workspace and compare
results with the CLI's output for the same workspace.

**Acceptance Scenarios**:

1. **Given** a running run, **When** its owner adds a constraint or review through the API, **Then** the
   supervisor takes it into account as in the CLI (FR-016).
2. **Given** any run a member may view, **When** they request progress, **Then** they get the current
   leaderboard, tasks done and queued, budget used and status, no older than a few seconds.
3. **Given** a finished run, **When** a member requests export, **Then** they get the same document and
   machine-readable formats as the CLI (FR-018), with hypotheses labelled unverified.

---

### User Story 5 - Deploy and tear down repeatably (Priority: P2)

An administrator deploys the whole system into an empty GCP project in an EU region from the
repository with documented commands, and can later remove every billable resource with a
documented teardown.

**Why this priority**: The deployment must be reproducible and leave nothing billing behind.

**Independent Test**: Validate the deployment definition offline (formatting and static checks) and
follow the documented steps; teardown lists every created resource and how it is removed.

**Acceptance Scenarios**:

1. **Given** an empty GCP project, **When** the administrator follows the deployment guide, **Then**
   every component is created in EU locations, with one service identity per component and no keys.
2. **Given** a deployed system, **When** the administrator runs the teardown, **Then** every resource
   the deployment created is removed, and the guide says what (if anything) is deliberately kept,
   such as exported results.

### Edge Cases

- Two workers pick up the same run at once (a retry overlapping a slow shutdown): only one may make
  progress; the other stops without changing state.
- A member steers a run while its worker is between executions: the input is stored and applied when
  the worker resumes.
- A run is deleted while running: the worker stops at the next task boundary and nothing more is
  written.
- The team list removes a member who owns runs: their runs stay, read-only, and an administrator can
  stop or delete them.
- The month rolls over during a run: spend counts toward the month in which each call was made.
- Persisted state from an older schema: migrated forward, or refused with a documented message.
- The cost of an in-flight call is not yet known when the cap is checked: a run stops at the next
  task boundary after the cap is exceeded, and the overshoot is bounded by the tasks in flight.

## Requirements *(mandatory)*

### Functional Requirements

**Execution**

- **FR-B01**: Runs MUST execute in workers separate from the API, so a run continues with no client
  connected.
- **FR-B02**: A run MUST survive worker restarts and maximum execution time limits, resuming from
  persisted state without repeating completed tasks; in-flight tasks MAY be retried.
- **FR-B03**: A run MUST continue automatically in a new worker execution when the previous one ends
  before the run is finished, until it finishes, is stopped, or fails a configured number of resumes in
  a row.
- **FR-B04**: At most one worker MUST make progress on a run at any time.
- **FR-B05**: The safety screen of goals and hypotheses MUST run inside the worker, and no deployment
  or run setting may disable it (Principle III).

**Cost and idle behaviour**

- **FR-B06**: The deployment MUST have no always-on compute: every compute component scales to zero
  when no request or run is active.
- **FR-B07**: The architecture decision record MUST list every at-rest cost with a monthly estimate and
  show their sum is below the team ceiling.
- **FR-B08**: Every run MUST have a budget (wall-clock, tokens and/or cost), with a deployment default
  when the member sets none, and MUST stop gracefully when it is spent, leaving a usable result.
- **FR-B09**: A team-wide monthly spend cap MUST exist. When the month's recorded spend reaches it,
  new runs MUST be refused and running ones MUST stop gracefully. Unpriced calls are reported
  separately.

**Access**

- **FR-B10**: Every page and API operation MUST require sign-in; unauthenticated requests MUST be
  refused.
- **FR-B11**: Only accounts on the administrator-managed team list MUST be admitted.
- **FR-B12**: Each run MUST record its owner. Access rules (view, steer, stop, delete, export, admin
  settings) per role MUST be documented and enforced: members view all runs and change only their
  own; administrators may change any run and the team settings.
- **FR-B13**: Administrative changes (team list, default budget, team cap) MUST be recorded with who
  made them and when.

**API**

- **FR-B14**: The API MUST offer every scientist-facing CLI operation: create a goal and run, start,
  stop and resume, steer (FR-016), view progress, view hypotheses with reviews, matches, rating
  history, cluster, lineage and provenance (FR-017), tournament records, and export (FR-018).
- **FR-B15**: Progress MUST be observable while a run executes, no older than a few seconds.

**Data and residency**

- **FR-B16**: The deployment MUST place storage and compute in EU locations by default, and every
  model call MUST record where it was processed (`specs/002-vertex-model-gateway/`). EU is a
  preference, not a hard constraint (requester, 2026-12-20): enforcing it with the region policy is
  an administrator's opt-in.
- **FR-B17**: The persistence choice MUST be documented with its schema changes and migration from
  the CLI's workspace format (or a documented incompatibility).

**Security and operations**

- **FR-B18**: No secret MUST appear in the repository, image, logs or run records. Each component MUST
  run as its own service identity with only the permissions it needs.
- **FR-B19**: Deployment MUST be repeatable from the repository, and teardown MUST be documented and
  remove every billable resource the deployment created.
- **FR-B20**: The CLI MUST keep working locally as today; the hosted deployment is an addition.
- **FR-B21**: The test suite MUST stay offline with fakes or stubs for every cloud service; tests that
  touch real cloud resources are opt-in.

### Key Entities

- **Team member**: an admitted account with a role (member or administrator).
- **Run** (extended): adds owner, budget source (member or default), worker state (queued, running,
  between executions, finished, stopped, failed) and resume count.
- **Worker lease**: which worker execution may currently make progress on a run, and until when.
- **Team settings**: default run budget, monthly cap and team list, each change with an audit
  entry. The region policy stays in the deployment's configuration file.
- **Monthly spend**: priced spend, unpriced call count and tokens for the current month.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-B01**: A run planned to last at least 3 hours completes after at least one forced worker
  restart and one execution time limit, with zero completed tasks repeated.
- **SC-B02**: With no active run for 24 hours, billed compute is zero, and documented at-rest costs
  are below the team ceiling.
- **SC-B03**: 100% of API operations refuse unauthenticated and non-admitted callers, and the access
  table matches observed behaviour for every role.
- **SC-B04**: No run and no month exceeds its budget by more than the cost of the tasks in flight
  when the limit was reached.
- **SC-B05**: An administrator can deploy into an empty EU project and tear everything down by
  following the guide, with no manual steps outside it.

## Assumptions

- Team size up to about 10 members, with up to 3 runs active at once.
- Sign-in uses Google accounts admitted by an administrator-managed list; roles are member and
  administrator.
- The team ceiling is configurable, with a default of 20 per month in USD (the currency of model
  prices), and covers model spend; at-rest infrastructure is estimated separately and kept well
  below it.
- Runs are visible to every member; only the owner or an administrator may change one.
- Model access is through workstream A's gateway; until A ships, any provider profile that passes the
  region policy works.

## Dependencies

- Workstream A (`specs/002-vertex-model-gateway/`) for the region policy and per-call location records.
- Workstream C (`specs/004-web-ui/`) consumes this API; the API contract is owned here.

## Out of Scope

- The web UI itself (workstream C), billing between members, other clouds, mobile apps, new agents,
  ranking changes and actions outside the run.
