# Feature Specification: Readable Research Directions and Source References

**Feature Branch**: `claude/project-thread-i0yc5u`

**Created**: 2026-12-20

**Status**: Implemented

**Input**: GitHub issue #40, "Hypothesis page shows internal record ids (`clu_…`, `src_…`) instead of
readable text and source links." A research direction is shown as its cluster id when its label is
empty, and model-written text (summary, rationale, experiment, assumptions written into them,
reviews, debates) shows raw source ids that a reader cannot follow.

## Context

Co-Scientist's trust rests on a reader being able to trace a claim to its evidence (Principle II).
The structured citation list of a hypothesis is already rendered as titles linked to the retrieved
sources, but the models also write source ids into free text, where they appear verbatim. Research
directions (Proximity clusters) are named by a model; when naming is skipped or fails, the label is
empty and the internal cluster id is shown instead. Neither id means anything to a scientist.

This feature changes only how stored records are presented. It changes no stored record, prompt,
agent behaviour or citation rule: a source id that does not name a source retrieved during the run
is still not presented as a verified citation (FR-020).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Follow an inline citation to its source (Priority: P1)

A member reads a hypothesis whose summary, rationale or proposed experiment, or one of its reviews or
debates, refers to sources by id. Each reference shows the source's title and links to it, the same
way the Sources list does.

**Why this priority**: A citation a reader cannot follow is no evidence at all; this is most of the
issue.

**Independent Test**: Seed the stub API with a hypothesis whose text contains two ids of retrieved
sources and one id of no retrieved source; check the text shows two linked titles and one neutral
placeholder, and no `src_…` id.

**Acceptance Scenarios**:

1. **Given** hypothesis text that names a source retrieved during the run, **When** the hypothesis is
   shown, **Then** the reference reads as the source's title linked to its URL.
2. **Given** hypothesis text that names a source id no retrieved source has, **When** it is shown,
   **Then** the reference reads "unavailable source" and is not a link.
3. **Given** a source whose URL is not http or https, **When** it is referenced inline, **Then** its
   title is shown without a link, as in the Sources list.
4. **Given** a hypothesis title or summary used as its name (run page, lineage, matches,
   leaderboard), **When** it names a source, **Then** the source title is shown as plain text.

---

### User Story 2 - See a readable research direction (Priority: P1)

A member sees which research direction a hypothesis belongs to, and the list of directions on the
tournament page, by name. A direction that has no name gets a neutral, numbered name.

**Why this priority**: The cluster id is the first visible defect in the issue and is cheap to fix.

**Independent Test**: Seed the stub API with two clusters, one labelled and one with an empty label;
check the hypothesis page and the tournament page show the label and "Unlabelled direction 2", and no
`clu_…` id.

**Acceptance Scenarios**:

1. **Given** a cluster with a label, **When** it is shown, **Then** its label is shown.
2. **Given** a cluster with an empty or blank label, **When** it is shown, **Then** it reads
   "Unlabelled direction N", where N is its position in the run's list of directions, the same on
   the hypothesis and tournament pages.

---

### User Story 3 - Readable export and command line (Priority: P2)

A member downloads the Markdown export, or a scientist runs `co-scientist hypotheses show`, and reads
the same text without raw source ids.

**Why this priority**: The export is what gets shared outside the tool; it must read the same as the
UI.

**Independent Test**: Export a run whose hypothesis text, reviews and research overview name
retrieved and unknown source ids; check the Markdown has linked titles and "unavailable source", and
no `src_…` id.

**Acceptance Scenarios**:

1. **Given** a run whose model-written text names sources, **When** it is exported as Markdown,
   **Then** each retrieved source reads as a Markdown link with its title and URL, and an unknown id
   reads "unavailable source".
2. **Given** a hypothesis whose structured citation list holds an id of no retrieved source, **When**
   it is exported, **Then** the Sources entry reads "unavailable source" with the existing unverified
   note, not the id.
3. **Given** a hypothesis with sources named in its text, **When** `hypotheses show` prints it,
   **Then** each reference reads as the title followed by the URL.
4. **Given** any export or JSON output, **When** it is produced, **Then** the machine-readable JSON
   keeps the stored records unchanged, ids included.

---

### User Story 4 - Follow an inline mention of a hypothesis (Priority: P1)

A member reads a research overview that names a hypothesis by its id ("postulated by `hyp_…`"). The
mention shows that hypothesis's title and, in the web UI, links to its page. The same holds in every
other text User Story 1 and User Story 3 cover. (Added 2026-12-25: the agents receive hypothesis ids
in their prompts and repeat them in prose, which the first version of this feature left as written.)

**Why this priority**: The overview is the first thing a member reads, and an id says nothing there.

**Independent Test**: Seed a run whose overview, feedback, hypothesis text, reviews and debates name
one visible and one unknown hypothesis id; check that the title and "unavailable hypothesis" are
shown on every page, in the Markdown export and by `hypotheses show`, and no such id in the text.

**Acceptance Scenarios**:

1. **Given** text that names a hypothesis of the run, **When** it is shown in the web UI, **Then** the
   mention reads as the hypothesis's title, or the start of its summary when untitled, linked to its
   page.
2. **Given** the same text in the Markdown export or `hypotheses show`, **When** it is produced,
   **Then** the mention reads as that name in quotation marks.
3. **Given** text that names a withheld hypothesis or one the run does not have, **When** it is shown,
   **Then** the mention reads "unavailable hypothesis" and is not a link.
4. **Given** a debate that names a rejected or unranked hypothesis, **When** the tournament page is
   shown, **Then** the mention still reads as its title.

### Edge Cases

- Several ids in one bracket, such as `[src_A, src_B]`: each id is replaced in place; the
  surrounding punctuation stays.
- A source with no title: its URL is used as the text, as in the Sources list.
- A title containing Markdown brackets: escaped in the Markdown export so the link stays intact.
- A review truncated for the export: a source id is never cut in half by the truncation.
- Text that only looks like an id (wrong length or characters, such as `src_1`): left as written.
- Hypothesis, run and match ids that the export and command line print on purpose, outside free text
  (the id under each hypothesis heading, "Evolved from", the "Not ranked" list), are out of scope.
- A hypothesis title that itself names a hypothesis: inside a mention of the first, the second reads
  "another hypothesis", so that names never nest.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-R01**: Wherever a cluster is shown to a person (hypothesis page, tournament page), the system
  MUST show its label, or "Unlabelled direction N" when the label is empty or blank, and MUST NOT
  show the cluster id.
- **FR-R02**: Wherever model-written or scientist-written text is shown to a person (hypothesis page,
  run page, tournament page, Markdown export, `hypotheses show`), every well-formed source id in it
  MUST be replaced by the title (or URL when untitled) of the source retrieved during the run under
  that id, as a link where the surface allows links and the URL is http or https.
- **FR-R03**: A well-formed source id that names no source retrieved during the run MUST be shown as
  "unavailable source", never as the id and never as a link (FR-020).
- **FR-R04**: The hosted API MUST let the UI look up every source retrieved during a run (id, title,
  URL), so references outside a hypothesis's structured citation list resolve.
- **FR-R05**: Stored records and the JSON outputs (`--json`, JSON export, API record payloads) MUST
  remain unchanged; the substitution is presentation only.
- **FR-R06**: Tests MUST be offline and cover the label fallback and the id-to-link substitution in
  the UI, the Markdown export and the command line.
- **FR-R07**: In the text FR-R02 covers, every well-formed hypothesis id MUST be replaced by the name
  (title, or the start of the summary when untitled) of the run's hypothesis with that id, linked to
  its page where the surface allows links.
- **FR-R08**: A well-formed hypothesis id that names a withheld hypothesis, or none of the run's, MUST
  be shown as "unavailable hypothesis", never as the id, a title or a link (FR-021).

### Key Entities

- **Source reference**: a source id inside free text; resolved against the run's retrieved sources.
- **Research direction**: a Proximity cluster as shown to a person: its label or a numbered fallback.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-R01**: For a run whose clusters and sources exist, no `clu_…` or `src_…` id appears on the
  hypothesis page, the run page, the tournament page or the Markdown export.
- **SC-R02**: 100% of inline references to retrieved sources link to the same URL as the Sources list.
- **SC-R03**: 0 references to unretrieved sources are shown as links.
- **SC-R04**: No `hyp_…` id appears in the text of the hypothesis, run and tournament pages, or inside
  free text in the Markdown export.

## Assumptions

- "The export" in the issue's acceptance criteria means the Markdown document export. The JSON
  export is machine-readable data in which ids are keys, and stays as stored (FR-R05).
- Inline references show the source title rather than a number pointing into the Sources list; the
  issue's acceptance criteria ask for the title and URL.
- The models keep writing ids; prompts are not changed here. Asking the models not to put ids in
  prose would change prompt versions and recordings and can be a separate change.
- A well-formed source id is `src_` followed by 26 upper-case Crockford base-32 characters, the form
  every stored source id has. A well-formed hypothesis id is `hyp_` followed by the same.

## Dependencies

- Hypothesis engine export and CLI (`specs/001-hypothesis-engine/`).
- Hosted API (`specs/003-gcp-team-workers/contracts/api.md`) and web UI (`specs/004-web-ui/`).

## Out of Scope

- Changing prompts, the Proximity agent or stored labels; naming unlabelled clusters with a model.
- Hiding hypothesis, run or match ids that are shown on purpose, outside free text.
