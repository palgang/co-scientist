# Feature Specification: Web UI for Submitting, Steering and Inspecting Runs

**Feature Branch**: `claude/project-thread-bgzfcd`

**Created**: 2026-12-20

**Status**: Draft

**Input**: GitHub issue #26 (workstream C of epic #23): "Web UI for submitting, steering and inspecting
runs." A signed-in team member can do everything the scientist-facing CLI flow does, plus tournament
and leaderboard views. Built on workstream B's API (`specs/003-gcp-team-workers/`).

## Context

Team members should not need the CLI. The UI is the main way they use the hosted deployment: submit
a goal, watch the run, steer it, read hypotheses with their evidence, and export results. It adds
nothing the API does not already allow and enforces nothing on its own: access rules, budgets and
safety live in workstream B. It must make Co-Scientist's trust signals visible: every hypothesis is
unverified until a human records otherwise, provenance is shown, and non-EU processing is marked.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Submit a goal and follow the run (Priority: P1)

A member signs in, writes a research goal with optional constraints, preferences and seed ideas,
picks a budget (or keeps the default), and starts a run. They then watch live progress: status, the
current leaderboard, tasks done and queued, and budget used.

**Why this priority**: Without submit and progress there is no UI.

**Independent Test**: Against a stub API with a scripted run, submit a goal, then check the progress
view updates as the stub advances, without a manual refresh.

**Acceptance Scenarios**:

1. **Given** a signed-in member, **When** they submit a goal, **Then** the run starts and they land on its
   progress view.
2. **Given** a goal refused by the safety screen, **When** the API reports the refusal, **Then** the UI
   shows the refusal and its stated reason, and offers no way to override it.
3. **Given** a running run, **When** the member keeps the progress view open, **Then** status,
   leaderboard, tasks and spend update within a few seconds of the API reporting a change.
4. **Given** the team cap is reached, **When** a member tries to start a run, **Then** the UI shows the
   refusal with the cap and the month's spend.

---

### User Story 2 - Inspect hypotheses with their evidence (Priority: P1)

A member opens any hypothesis and sees its text, the "unverified" label, its reviews, the matches it
played with their outcomes, its rating history, its cluster and lineage, and its provenance
(producing agent, method, parents, sources, model, prompt version, location and any non-EU
processing).

**Why this priority**: Trust in a hypothesis depends on being able to trace it (Principle II).

**Independent Test**: Seed the stub API with a hypothesis that has reviews, matches, parents, sources
and a non-EU call; check every item appears on its detail view.

**Acceptance Scenarios**:

1. **Given** any hypothesis, **When** it is shown anywhere in the UI, **Then** it carries the same
   unverified label as in the CLI unless a human has recorded otherwise.
2. **Given** a hypothesis detail view, **When** it opens, **Then** reviews, matches, rating history,
   cluster, lineage and provenance are all reachable from it.
3. **Given** a cited source, **When** shown, **Then** it links to the retrieved source; unverifiable
   claims carry the Reflection agent's mark.

---

### User Story 3 - Steer a run (Priority: P2)

The run's owner adds or edits constraints, writes a review, adds their own hypothesis, and marks
hypotheses as preferred or rejected, while the run is running or between runs.

**Why this priority**: Principle I requires the scientist to stay in the loop.

**Independent Test**: As the owner, perform each steering action against the stub API and check the
request sent; as a non-owner, check the controls are not offered and a forced request's refusal is
shown.

**Acceptance Scenarios**:

1. **Given** the owner, **When** they steer, **Then** the action is sent and its result is shown.
2. **Given** a member who does not own the run, **When** they view it, **Then** steering, stop and
   delete controls are not offered.

---

### User Story 4 - Tournament and leaderboard views (Priority: P2)

A member sees the tournament: the leaderboard over time, the matches played with their debates and
outcomes, and how hypotheses group into research directions.

**Why this priority**: The issue asks for richer views than the CLI.

**Independent Test**: Seed the stub API with a finished tournament; check the leaderboard history,
match list and match detail match the seeded records.

**Acceptance Scenarios**:

1. **Given** a run with matches, **When** the member opens the tournament view, **Then** the
   leaderboard and its history, and each match with participants, debate and winner, are shown.
2. **Given** clusters, **When** shown, **Then** hypotheses are grouped by research direction.

---

### User Story 5 - Export and run list (Priority: P3)

A member sees the list of runs they may view, with owner, status and spend, and downloads a run's
export in the document and machine-readable formats.

**Why this priority**: Export finishes the flow; the list is how members find runs.

**Independent Test**: With the stub API, check the list shows only what the API returns and the
export downloads are the API's files.

**Acceptance Scenarios**:

1. **Given** a member, **When** they open the run list, **Then** they see exactly the runs the API lets
   them view, with owner, status and spend.
2. **Given** a run, **When** they export, **Then** they download the same formats as the CLI export.

### Edge Cases

- The session expires during use: the member is asked to sign in again and returns to the same view.
- The API is starting up after idle (cold start): the UI shows a loading state, not an error, for the
  first request.
- A run is deleted by its owner while another member views it: the viewer is told it no longer exists.
- Very long runs with hundreds of hypotheses: lists are paginated or virtualised and stay usable.
- A hypothesis withheld as unsafe: it does not appear, and the run shows how many were withheld.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-C01**: The UI MUST cover submit (goal, constraints, preferences, seed ideas, budget), live
  progress, steering, hypothesis detail with reviews, matches, rating history, cluster, lineage and
  provenance, export, a run list, and tournament and leaderboard views.
- **FR-C02**: The UI MUST use only workstream B's API, and MUST NOT expose an operation the API would
  refuse for the signed-in member.
- **FR-C03**: The UI MUST be reachable only after sign-in, through the same access control as the API.
- **FR-C04**: Every hypothesis shown MUST carry the unverified label as in the CLI, and provenance MUST
  be shown as recorded, including any non-EU processing.
- **FR-C05**: Safety refusals, budget stops and cap refusals MUST be shown with their reasons, and the
  UI MUST offer no way to override them.
- **FR-C06**: Live progress MUST update without a manual refresh, within a few seconds of the API.
- **FR-C07**: Hosting the UI MUST add no always-on compute; its option and idle cost MUST be justified
  in the architecture decision record, including whether a load balancer's fixed fee is needed.
- **FR-C08**: The UI MUST be usable on current desktop browsers and meet basic accessibility (keyboard
  navigation, labelled controls, sufficient contrast).
- **FR-C09**: Tests MUST be offline, against a stub API.

### Key Entities

The UI owns no data. It presents the run, hypothesis, review, match, cluster, provenance, progress
and spend records defined by the hypothesis engine and workstream B.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-C01**: A new member can submit a goal and reach the run's progress view in under 2 minutes
  without instructions.
- **SC-C02**: Every scientist-facing CLI operation has an equivalent in the UI.
- **SC-C03**: Progress changes appear in the UI within 5 seconds of the API reporting them.
- **SC-C04**: 100% of displayed hypotheses carry the unverified label and a path to their provenance.
- **SC-C05**: Serving the UI while idle costs no compute.

## Assumptions

- Desktop browsers only; mobile layouts are not required.
- English only.
- The UI is served from the same deployment as the API, behind the same sign-in, unless research
  finds a cheaper option that keeps sign-in.

## Dependencies

- Workstream B's API and access rules (`specs/003-gcp-team-workers/`).
- Workstream A's per-call location records for showing non-EU processing.

## Out of Scope

- Mobile apps, API changes beyond what workstream B defines, administration screens beyond what
  B's API offers, and billing between members.
