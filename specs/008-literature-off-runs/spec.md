# Feature Specification: Runs Without Literature Search

**Feature Branch**: `claude/project-thread-ue15w3`

**Created**: 2026-12-22

**Status**: Implemented

**Input**: "The main question is whether looking for the sources is making the application achieve
better results than simply generating hypothesis from research goal and the model's own knowledge."
The project owner agreed to a comparison of runs with literature search on and off, everything else
unchanged, judged blind. This feature supplies the search-off run and the blinded materials.

## Context

Generation, Reflection (full and deep reviews) and Evolution (its evidence-strengthening strategy)
search the literature (specs/001 FR-005, FR-006, FR-010; specs/007). Configuration can already turn
the search off for a workspace (`source = "none"`), but the agents' instructions do not change: they
still tell the model to search, to judge novelty against the literature and to rate the evidence it
found. Such a run asks the model for something it cannot do, so comparing it with a normal run would
measure the mismatch as well as the value of sources.

Ratings from the tournament compare hypotheses within one run only, so two runs have to be compared
by judges who cannot tell which run a hypothesis came from.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Run without literature search (Priority: P1)

A scientist plans a run with literature search off, without editing the configuration. No agent
searches, and every agent that would have searched is told to work from the model's own knowledge.

**Why this priority**: Without it there is no fair search-off run to compare.

**Independent Test**: Plan and complete a run with search off and check that no agent was offered a
search, no instruction asked for one, and no hypothesis or review carries a source.

**Acceptance Scenarios**:

1. **Given** a configuration that searches, **When** the scientist plans a run with search off,
   **Then** that run's plan shows no literature for every agent, and later runs still search.
2. **Given** a run with search off, **When** Generation, a full review, a deep review or the
   evidence-strengthening strategy executes, **Then** its instructions do not ask for a search and
   do ask the model to use its own knowledge and to name no specific publications.
3. **Given** a full or deep review in a run with search off, **When** it is stored, **Then** it has
   no evidence strength, because no evidence was retrieved, and lists what it could not verify.
4. **Given** a run with search on, **When** any agent executes, **Then** its instructions are the
   same as before this feature.
5. **Given** a run planned with search off, **When** it is paused and resumed, **Then** search stays
   off.

---

### User Story 2 - Blinded comparison of two runs (Priority: P2)

An evaluator builds packets that pair the leading hypotheses of a search-on run and a search-off run
on the same goal, with everything that reveals which is which removed.

**Why this priority**: The runs only answer the question once they are compared blind.

**Independent Test**: Build packets from two stored runs and check the pairing, the absence of
source references, and that the key alone holds the assignment.

**Acceptance Scenarios**:

1. **Given** two completed runs on the same goal, one with search on and one off, **When** packets
   are built, **Then** hypotheses are paired by rank, in a random order recorded in the key.
2. **Given** hypothesis text with source ids, web addresses or DOIs, **When** it is put in a packet,
   **Then** they are removed and the surrounding text is kept.
3. **Given** two runs that differ in more than literature search, that did not complete, that
   stopped on their budget, or whose search-on run cited no source, **When** packets are requested,
   **Then** nothing is written and every reason is listed.

### User Story 3 - Automated comparison of repeated runs (Priority: P1)

An evaluator compares repeated search-on and search-off runs on the same goals without a human judge
and learns whether search changes the hypotheses more than running the system again does.

**Why this priority**: The project owner's reading of the question: if sources have no material
effect, runs with and without them give very similar hypotheses.

**Independent Test**: Compare stored runs whose hypotheses are known to be the same or different and
check the similarities, the gap and the probability.

**Acceptance Scenarios**:

1. **Given** at least two completed runs with search on and two with it off per goal, **When** they
   are compared, **Then** the report gives, per goal and overall, the similarity of runs with the
   same setting, of runs with different settings, the gap between them, and how likely a gap at
   least that large is by chance.
2. **Given** no judging model is named, **When** runs are compared, **Then** only wording is
   compared and no model is called.
3. **Given** a judging model, **When** ideas are compared, **Then** the model is not told which runs
   searched and sees no source references, and the report states what the judging cost.
4. **Given** too few runs, or runs that are not comparable, **When** a comparison is requested,
   **Then** no model is called, nothing is written and every reason is listed.

### Edge Cases

- Runs of a goal have different numbers of ranked hypotheses: the same number is taken from each,
  because a longer list makes a close match more likely.
- The judging model leaves out a hypothesis or gives an invalid answer: the comparison stops with an
  error rather than counting it as no overlap.

- The configuration already has search off: the option changes nothing.
- The configuration names a fallback or turns DOI checks on: with search off, neither is used.
- A model names a source although search is off: it is dropped, as any unretrieved source is
  (001 FR-020).
- The scientist supplied starting hypotheses: they are left out of the packets, which compare only
  what the system wrote.
- The two runs have different numbers of ranked hypotheses: pairs are made up to the shorter list.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The scientist MUST be able to turn literature search off for a single run when planning
  it. The choice MUST be stored with the run and MUST NOT change the workspace configuration.
- **FR-002**: With search off, no agent in the run may search the literature or the web, and no
  cited DOI may be checked, whatever fallback or DOI setting is configured.
- **FR-003**: With search off, by this option or by configuration, the instructions for Generation's
  literature exploration, full reviews, deep reviews and the evidence-strengthening strategy MUST
  ask for the model's own knowledge instead of a search, and MUST otherwise ask for the same work.
- **FR-004**: Those instructions MUST tell the model not to name specific publications, and reviews
  MUST list claims that would need a source to verify.
- **FR-005**: A review written with search off MUST NOT record an evidence strength. This narrows
  specs/007 FR-015 to runs that search.
- **FR-006**: Instructions used when search is on MUST be unchanged. Provenance MUST show which
  instructions produced each hypothesis.
- **FR-007**: The evaluation materials MUST support pairing a search-on run with a search-off run by
  rank, using system-written hypotheses only, with source ids, web addresses and DOIs removed and
  the order randomised from a recorded seed.
- **FR-008**: Pairing MUST be refused, with all reasons, unless both runs completed without stopping
  on their budget, share goal, evaluation criteria, models and run settings, differ in literature
  search, and the search-on run has at least one cited source.

- **FR-009**: The comparison MUST group runs by goal and literature setting, need at least two runs
  of each setting per goal, and apply the checks of FR-008 to every search-on and search-off pair.
- **FR-010**: It MUST use system-written ranked hypotheses only, equally many from each run of a goal,
  with references removed as in FR-007.
- **FR-011**: The similarity of two runs MUST be the average, over both directions, of each
  hypothesis's closest match in the other run, on a scale of 0 to 100. Wording MUST be compared
  without a model. Ideas MUST be compared only when a judging model is named.
- **FR-012**: The probability MUST come from relabelling runs within each goal over every possible
  relabelling, and the report MUST state the reading rules it applied and that a difference does
  not show an improvement.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A completed run with search off makes zero literature requests and stores zero sources.
- **SC-002**: A run with search on sends the same instructions as before this feature.
- **SC-003**: No packet contains a source id, web address or DOI.
- **SC-004**: Workspaces recorded before this feature open and resume with no manual step.

- **SC-005**: Repeating a comparison without a judging model gives identical results.

## Assumptions

- One switch covers every searching step, because the question is about the application as a whole.
  The comparison will not show which step a difference comes from.
- The option is on the command line. The hosted service and web UI are out of scope: the comparison
  can be run from the command line with the same models.
- Hypotheses that name authors or papers in prose may still hint at their origin. The evaluation
  asks judges to guess the origin, so the effect is measured rather than assumed away.
- Starting any paid run needs the project owner's approval and is not part of this feature.
