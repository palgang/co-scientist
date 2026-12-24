# Feature Specification: Raise the cost limit when resuming a run

**Feature Branch**: `claude/project-thread-2o4gcb`

**Created**: 2026-12-24

**Status**: Implemented, pending acceptance

**Input**: GitHub issue #57, "Feature: resume run with additional budget", with the author's answers to its open questions: only the cost limit can be extended; the scientist enters a new absolute limit, not an increment; there is no upper bound or admin override; the final overview and meta-review reserve applies again after each extension.

## Clarifications

### Session 2026-12-24 (settled from issue #57)

- Q: Which budget dimensions can be extended? → A: Cost only (author). The time, token and iteration limits stay as they were.
- Q: Is the entry an increment or a new limit? → A: A new absolute limit (author). Where the issue's criteria say "previous limit plus the addition", the effective limit is the number entered.
- Q: Is there an upper bound, or an administrator override? → A: No (author). The team's monthly cap still applies, unchanged.
- Q: Does the reserve for the final overview and meta-review apply again? → A: Yes (author). A run that stops again after a raise writes its closing feedback and overview again, even if it is still in the same iteration, so they describe the new work.
- Q: What does resuming with no new limit do, when the run stopped on its cost limit? → A: It is refused, with a message saying that a higher limit is needed. Until now it was accepted and the run stopped again at once.
- Q: What if the run stopped at the team's monthly cap, below its own limit? → A: Nothing changes. Its own limit is not what stopped it, so it is resumed without a new limit, when the cap has room again.
- Q: What if the run also used up its time or token limit? → A: A higher cost limit could not make it do more work, so none is offered, and one sent anyway is refused with the limit that is in the way.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Continue a run that ran out of money (Priority: P1)

A team member opens a run that stopped because it reached its cost limit. They choose Resume, see how much the run has used of its limit, enter a higher limit and confirm. The run continues from where it stopped, repeats no finished work, and runs until the new limit is spent or its stopping rule is met.

**Why this priority**: This is the request. Today such a run cannot do any more work.

**Independent Test**: Stop a run on its cost limit, resume it with a higher limit, and check that it completes new tasks, repeats none, and stops within 5% of the new limit.

**Acceptance Scenarios**:

1. **Given** a run stopped on its cost limit, **When** its owner chooses Resume in the run view, **Then** a field for the new cost limit appears with the amount used and the current limit.
2. **Given** the owner enters a limit above the current one, **When** they confirm, **Then** the run's cost limit is that amount and the run does more work.
3. **Given** the entry is empty, zero, negative, not a number, or not above both the current limit and the amount already used, **When** the owner confirms, **Then** the request is refused with a message saying why, and the run is unchanged.
4. **Given** a run continued this way reaches the new limit, **When** it stops, **Then** it has not exceeded that limit by more than 5%, and its closing feedback and research overview cover the work done since the raise.
5. **Given** a member who is neither the owner nor an administrator, **When** they send a resume with a new limit, **Then** it is refused, as resume is today.

---

### User Story 2 - See who raised the limit (Priority: P2)

Anyone looking at the run later sees its current limit and every time it was raised: from what, to what, by whom and when.

**Why this priority**: Spending more than first agreed must be traceable, but the run can continue without it.

**Independent Test**: Raise a run's limit twice and check that both changes are listed on the run view with their amounts, person and time.

**Acceptance Scenarios**:

1. **Given** a run resumed with a new limit, **When** anyone opens it, **Then** the previous limit, the new limit, who raised it and when are shown.
2. **Given** the run is working again, **When** anyone opens it, **Then** used and left are shown against the new limit.

---

### User Story 3 - The same from the command line (Priority: P2)

A scientist running locally raises the limit in the command that resumes the run.

**Why this priority**: The web and the command line keep the same semantics (spec 001, FR-016).

**Independent Test**: Stop a local run on its cost limit and resume it with a new limit; repeat the refusals of Story 1 and compare the outcomes.

**Acceptance Scenarios**:

1. **Given** a local run stopped on its cost limit, **When** the scientist resumes it with a higher limit, **Then** it continues and the raise is recorded.
2. **Given** any entry that the web refuses, **When** it is given on the command line, **Then** it is refused with the same message and the run is unchanged.

---

### User Story 4 - Other resumes are unchanged (Priority: P1)

Resuming a run that was paused, or that stopped for another reason than its own cost limit, works exactly as before.

**Why this priority**: The feature must not break the existing way to resume.

**Independent Test**: Resume a paused run and a run stopped at the team's monthly cap without a new limit; both continue as before and no field is offered.

**Acceptance Scenarios**:

1. **Given** a paused run, **When** its owner opens it, **Then** the plain Resume control is shown and works as before.
2. **Given** a paused run, or one stopped by another limit or the team's cap, **When** a resume with a new cost limit is sent, **Then** it is refused with the reason and the run is unchanged.

### Edge Cases

- The run stopped just short of its limit because the next task would not fit: this is a stop on the cost limit too, and a new limit is needed.
- Such a run also has a token limit, so either could have been the one that was short: a new cost limit is offered but not required.
- The new limit is only slightly higher than the amount used: it is accepted, but the run may stop again because the next task does not fit. The existing overview is then kept, since there is nothing new to describe.
- The new limit is above what the team has left this month: it is accepted and recorded, and the run stops at the team's cap as it does today.
- The team's cap or the number of active runs refuses the resume: the limit is not raised.
- Two people resume at the same time: one succeeds, the other is told that the run is no longer stopped, and only one raise is recorded.
- A model with no known price adds nothing to the counted cost: a raise does not change that, and token and time limits still stop the run.
- The run was stored before this feature: it can be raised and resumed.
- The run is a draft, running, or finished: a new limit is refused.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Resuming a run that stopped on its own cost limit MUST accept a new cost limit in the same step, in the web UI, the API and the CLI.
- **FR-002**: The entry MUST be the new total limit in USD, and every place that asks for it MUST say so and show the amount used and the current limit.
- **FR-003**: The new limit MUST be a finite amount above both the current limit and the amount already used. Anything else MUST be refused with a message giving the reason, and MUST leave the run unchanged.
- **FR-004**: Resuming a run that stopped on its own cost limit without a new limit MUST be refused with a message saying that a higher one is needed, except where a token limit may be what stopped it.
- **FR-005**: A run stopped on its own cost limit is one that stopped for lack of budget while its own cost limit applied (not the team's lower monthly remainder) and neither its time nor its token limit is used up. For any other run the field MUST NOT be offered, a new limit MUST be refused with the reason, and resuming without one MUST behave as before.
- **FR-006**: Only the owner or an administrator MUST be able to raise the limit, under the same check as resume.
- **FR-007**: The run MUST continue from its saved state without repeating finished tasks, with the new limit as its cost limit and all other limits, the models and the stopping rule unchanged.
- **FR-008**: Every raise MUST be recorded with the run: previous limit, new limit, who and when. In the team deployment it MUST also be in the audit log.
- **FR-009**: The run view and the CLI status MUST list the raises and show used and left against the limit in effect.
- **FR-010**: Budget enforcement MUST hold for the new limit as for the first one (spec 001 FR-014, SC-005), including the reserve for the closing feedback and overview.
- **FR-011**: When a raised run stops again after new reviews or matches, its closing feedback and research overview MUST be written again, also within the iteration in which it stopped before. The earlier ones MUST be kept, and the latest MUST be the one shown.
- **FR-012**: Spending already counted MUST stay counted: a raise never resets the amount used.
- **FR-013**: The web and the CLI MUST share one rule, so the same run and entry get the same answer in both.
- **FR-014**: Runs stored before this feature MUST still load, and MUST be resumable with a raise. Runs and records written with it MUST remain readable by the previous release.

### Key Entities

- **Budget raise**: One increase of a run's cost limit: the run, the previous limit, the new limit, who made it and when. A run has any number of them, in order.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A member can continue a run that stopped on its cost limit in under 30 seconds, without leaving the run view.
- **SC-002**: In 100% of tested raises with room for at least one task, the run completes new work and repeats no finished task.
- **SC-003**: No tested run exceeds a raised limit by more than 5%.
- **SC-004**: 100% of invalid entries are refused with a reason and leave the run unchanged, with the same answer from the web and the CLI.
- **SC-005**: Every raise can be read back with its amounts, person and time.
- **SC-006**: All existing tests of pausing, resuming and stopping pass unchanged.

## Assumptions

- The author's answers in the issue decide where they differ from its acceptance criteria, which were drafted before them.
- "Who" is the signed-in member in the team deployment. The local CLI has one user and no sign-in, so it records "scientist".
- Out of scope: changing the budget of a running run, lowering a limit, raising the time, token or iteration limits, per-user or per-team quotas, and changing the stopping rule. A run that ended at its iteration limit or with a stable leaderboard is complete and still cannot be resumed.
- Sensitive changes to flag in the PR: budget enforcement and persisted run state.
