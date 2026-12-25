# Feature Specification: Research Overview on the Run Page

**Feature Branch**: `claude/project-thread-27ial2`

**Created**: 2026-12-21

**Status**: Draft

**Input**: GitHub issue #42: "Show the research overview on the run page." The hosted web UI's run
page shows progress and hypotheses but not the run's research overview, which today is only
readable in the Markdown or JSON export. While a run has no overview yet, the page should say so.
Optionally, show the latest per-iteration meta-review feedback.

## Context

The research overview is the Meta-review agent's closing synthesis of a run: a text summary and a
set of research directions, each with the hypotheses that support it and suggested next
experiments (specs/001-hypothesis-engine, FR-012). It is the run's main conclusion, yet a member
of the hosted deployment (specs/004-web-ui) can only read it by downloading an export. During a
run the Meta-review agent also writes feedback after each iteration (FR-011), which the page does
not show either.

This feature shows both on the run page. It adds no new data: both are already recorded. It must
show nothing the export would hold back: hypotheses withheld by the safety screen, and any
meta-review written before a withholding, stay out of the page exactly as they stay out of the
export (FR-021).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Read a finished run's overview on its page (Priority: P1)

A member opens a finished run and reads its research overview on the run page: the summary text,
then each research direction with its supporting hypotheses (each linking to its hypothesis page)
and its suggested next experiments.

**Why this priority**: The overview is the run's conclusion; today it takes a download to read it.

**Independent Test**: Seed the stub API with a finished run that has an overview with two
directions; open the run page and check every part of the overview appears, matching the
Markdown export's "Research overview" section.

**Acceptance Scenarios**:

1. **Given** a run with a research overview, **When** a member opens its run page, **Then** a
   "Research overview" section shows the overview text and, for each direction, its title,
   summary, supporting hypotheses as links to their pages (by title, with the unverified label)
   and its suggested next experiments.
2. **Given** a run with more than one overview (for example after it was resumed and finished
   again), **When** its page opens, **Then** only the latest overview is shown, the same one the
   export contains.
3. **Given** an overview that mentions a hypothesis later withheld by the safety screen, **When**
   the page opens, **Then** that overview is not shown, as in the export, and the section reads
   as for a run without an overview.

---

### User Story 2 - Know why there is no overview yet (Priority: P1)

A member opens a run that has no overview and is told why, instead of finding the section
missing.

**Why this priority**: Without it, a missing overview looks like a fault.

**Independent Test**: With the stub API, open runs in each state without an overview and check
the message.

**Acceptance Scenarios**:

1. **Given** a queued, running, between-segments, paused or stopped run without an overview,
   **When** its page opens, **Then** the section says the overview will be written when the run
   finishes.
2. **Given** a completed or failed run without an overview, **When** its page opens, **Then** the
   section says the run finished without a research overview.
3. **Given** a run that is not yet planned or was refused, **When** its page opens, **Then** no
   overview section is shown; the page's existing planning or refusal message stands.

---

### User Story 3 - Follow the latest meta-review feedback during a run (Priority: P2)

While a run is in progress, a member sees the Meta-review agent's latest per-iteration feedback,
labelled with its iteration, so the page shows where the run is heading before the overview
exists.

**Why this priority**: Useful during long runs, but the overview is the main need.

**Independent Test**: Seed the stub API with feedback for iterations 1 and 2; check the page shows
only iteration 2's text with its iteration number, and updates when iteration 3's feedback
arrives.

**Acceptance Scenarios**:

1. **Given** a run with per-iteration feedback, **When** its page opens, **Then** the latest
   feedback is shown with its iteration number.
2. **Given** a running run, **When** new feedback is recorded, **Then** the page shows it at the
   next refresh, without a manual reload.
3. **Given** a run without feedback, **When** its page opens, **Then** no feedback block is shown.

### Edge Cases

- An overview direction lists a hypothesis that was rejected: it is still listed and linked, as in
  the export.
- An overview direction lists a hypothesis the page cannot name (not in the run's list): it is
  shown by its identifier.
- A direction has no supporting hypotheses or no next experiments: those parts are omitted.
- Overview or feedback text contains markup or very long lines: it is shown as plain text, never
  interpreted, and wraps.
- The run is deleted while open: the existing "This run no longer exists" handling applies.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The run page MUST show a "Research overview" section for every planned run.
- **FR-002**: When the run has a research overview, the section MUST show the latest one: its text
  and each research direction's title, summary, supporting hypotheses (linked to their hypothesis
  pages, by title, each with the unverified label) and suggested next experiments.
- **FR-003**: When the run has no research overview, the section MUST say the overview will be
  written when the run finishes if the run can still continue (queued, running, between segments,
  paused, stopped), and that the run finished without one otherwise.
- **FR-004**: The run page MUST show the latest per-iteration meta-review feedback, with its
  iteration number, when there is any.
- **FR-005**: The overview and feedback shown MUST be exactly those the run's export would contain:
  meta-reviews written before a withholding are not shown, and withheld hypotheses are not listed.
- **FR-006**: The overview and feedback MUST be available to every member who may view the run,
  under the same access rules as the rest of the run, and through the team API only (specs/004
  FR-C02).
- **FR-007**: Overview and feedback text MUST be shown as plain text, never interpreted as markup,
  with source ids in it shown as the sources' titles, as elsewhere on the page
  (specs/005-readable-references).
- **FR-008**: While the run is active, the feedback and overview MUST refresh with the rest of the
  page, without a manual reload.
- **FR-009**: Tests MUST be offline, against a stub API or a local workspace.
- **FR-010**: On a wide page the overview and feedback MUST use the full width of the page's content
  area while keeping lines short enough to read: long text in two columns, and each direction's
  summary beside its hypotheses and next experiments. On a page too narrow for two columns
  the section MUST stack in one, without scrolling sideways itself.

### Key Entities

- **Research overview**: the Meta-review agent's closing summary of a run (text plus research
  directions). Already recorded; one per finish, the latest counts.
- **Research direction**: a titled theme with a summary, supporting hypotheses and suggested next
  experiments.
- **Meta-review feedback**: the Meta-review agent's per-iteration notes, numbered by iteration.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A member can read a finished run's research overview from its run page with no
  download, in one page load.
- **SC-002**: For every run, the overview on the page matches the export's "Research overview"
  section: same text, same directions, same hypotheses, same next experiments.
- **SC-003**: Every run page for a planned run states either the overview or why there is none.
- **SC-004**: New feedback during a run appears on the open page within 5 seconds of being
  recorded in the snapshot the team API serves.

## Assumptions

- The overview and feedback already recorded by the hypothesis engine are reused as they are; how
  and when they are written does not change.
- Only the latest feedback is shown; earlier iterations' feedback stays in the export.
- The overview and feedback sit on the run page itself, not on a separate view.
- English only, desktop browsers, as in specs/004-web-ui.

## Dependencies

- The hypothesis engine's meta-review records and export filtering (specs/001-hypothesis-engine
  FR-011, FR-012, FR-021).
- The team API (specs/003-gcp-team-workers) and the web UI (specs/004-web-ui).
- Readable source references in model text (specs/005-readable-references).

## Out of Scope

- Changing how or when the overview or feedback is generated, their prompts, or the export
  formats.
- Editing, regenerating or commenting on the overview from the UI.
- Showing every iteration's feedback history on the page.
