# Feature Specification: Credible Literature Sources

**Feature Branch**: `claude/project-thread-3m33eo`

**Created**: 2026-12-21

**Status**: Implemented

**Input**: GitHub issue #44, "Prefer credible literature sources (scholarly APIs first, OpenAlex and
Crossref, source types, evidence strength)." Nothing judges how credible a literature source is:
with the default configuration agents ground hypotheses in general web search, where a blog post
counts the same as a peer-reviewed paper. The issue asks for scholarly APIs first with web search as
the fallback, OpenAlex as an added scholarly source, Crossref to check cited DOIs, a type label on
every source, and evidence strength in Reflection reviews.

## Context

Generation, Reflection (full and deep reviews) and Evolution search the literature
(specs/001-hypothesis-engine, FR-005, FR-006, FR-010). Today the default source is the model
provider's built-in web search, and the open scholarly APIs (Europe PMC and arXiv) are used only
when a model has no built-in web search (FR-025). The one guarantee about sources is FR-020: a
citation must name a source retrieved during the run. That stops invented references but says
nothing about what kind of source was retrieved.

Not every scholarly source is equal: arXiv holds preprints, and Europe PMC indexes preprints next
to journal articles. Some published papers are later retracted. A scientist reading a hypothesis
needs to see which of its citations are peer-reviewed, which are preprints or web pages, and which
were retracted, and the reviewing agent should weigh them accordingly.

This feature changes which source is searched first, adds facts about each source (its type, a
retraction flag, its DOI and the result of a DOI check) and adds an evidence-strength judgement to
grounded reviews. It does not change the citation rule of FR-020.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Scholarly literature by default (Priority: P1)

A scientist starts a run without configuring literature. Agents search the scholarly APIs first.
When a scholarly search fails or finds nothing for a query, and the agent's model has built-in web
search, the agent may search the web instead for that step, and the run records that it did.

**Why this priority**: It is the smallest change with the largest effect: most citations come from
scholarly records instead of general web pages.

**Independent Test**: Plan a run with no `[literature]` settings and check that every literature
agent uses the scholarly source with web search as its fallback; run one Generation task whose
scholarly search returns nothing and check web search was offered and the fallback was recorded.

**Acceptance Scenarios**:

1. **Given** a configuration with no literature settings, **When** the scientist checks the model
   configuration, **Then** Generation, Reflection and Evolution show the scholarly source, and the
   ones whose model has built-in web search show web search as their fallback.
2. **Given** the scholarly source with web search as fallback and a model with built-in web search,
   **When** a scholarly search errors or returns no hits, **Then** web search becomes available to
   the agent for the rest of that step, and the run's event log says so.
3. **Given** the same settings and a model without built-in web search, **When** the run is
   planned, **Then** the plan notes that the web search fallback is unavailable for that agent, and
   the run still starts with scholarly sources only.
4. **Given** a configuration that sets the source to built-in web search explicitly, **When** a run
   is planned, **Then** it behaves as before this feature, including using the scholarly source for
   a model without built-in web search.
5. **Given** a configuration that uses only a local corpus, **When** a run is planned, **Then** no
   web search fallback is used unless the configuration asks for one.

---

### User Story 2 - See what kind of source each citation is (Priority: P1)

A scientist reading a hypothesis, its reviews, the export or the command line sees for each cited
source whether it is peer-reviewed, a preprint, a web page or a local document, and whether it has
been retracted.

**Why this priority**: The scientist judges a hypothesis by its evidence; the label makes weak or
retracted evidence visible at a glance.

**Independent Test**: Store sources of each type (one retracted) cited by a hypothesis; check the
hypothesis page, `hypotheses show` and the Markdown export show each type and the retraction.

**Acceptance Scenarios**:

1. **Given** a Europe PMC hit, **When** it is stored, **Then** its type is peer-reviewed, or
   preprint when Europe PMC marks it as one, and it is flagged retracted when Europe PMC lists it as
   a retracted publication.
2. **Given** an arXiv hit, **When** it is stored, **Then** its type is preprint.
3. **Given** a hit from built-in web search, **When** it is stored, **Then** its type is web,
   unless its address is a recognised preprint server or scholarly publisher, in which case it is
   preprint or peer-reviewed.
4. **Given** a local corpus hit, **When** it is stored, **Then** its type is local.
5. **Given** a run recorded before this feature, **When** its hypotheses are shown or exported,
   **Then** they open as before and their sources show the type "unknown".
6. **Given** a retracted source, **When** it is shown anywhere a citation is shown, **Then** it is
   marked as retracted.

---

### User Story 3 - Broader scholarly search with OpenAlex (Priority: P2)

Scholarly searches also query OpenAlex, which covers all fields, so a run outside the life sciences
still finds published work. Its metadata labels each hit and flags retracted work.

**Why this priority**: Europe PMC is biomedical and arXiv is preprints; without OpenAlex, other
fields get few peer-reviewed hits.

**Independent Test**: With recorded responses from all three scholarly services, search once and
check OpenAlex hits are included, a work found by two services appears once, each hit is labelled
from its metadata and a retracted OpenAlex work is flagged.

**Acceptance Scenarios**:

1. **Given** the scholarly source, **When** an agent searches, **Then** OpenAlex hits are included
   alongside Europe PMC and arXiv hits, the results are shared fairly between the services, and a
   work two services return (same DOI) appears once.
2. **Given** an OpenAlex work that is a journal or conference article, **When** it is stored,
   **Then** its type is peer-reviewed; a work OpenAlex types as a preprint, or that lives only in a
   repository, is a preprint.
3. **Given** an OpenAlex work marked as retracted, **When** it is stored, **Then** it is flagged
   retracted.
4. **Given** one scholarly service fails, **When** an agent searches, **Then** the others' hits are
   still returned.

---

### User Story 4 - Cited DOIs are checked (Priority: P2)

When an agent cites a source that has a DOI, the system checks the DOI against Crossref and records
whether it names a published record whose title matches. The result is shown with the citation.

**Why this priority**: It catches citations whose DOI does not exist or belongs to another work,
which FR-020 alone cannot.

**Independent Test**: With a stub Crossref service, have Generation cite three sources with DOIs
(one matching, one with another title, one unknown) and one without; check the recorded results
are verified, mismatch, not found and not checked, and that a Crossref outage leaves the task
successful with "not checked".

**Acceptance Scenarios**:

1. **Given** a cited source with a DOI, **When** the hypothesis or review that cites it is
   recorded, **Then** the source records the DOI check result: verified, mismatch or not found.
2. **Given** a cited source without a DOI, or DOI checks turned off, **When** it is recorded,
   **Then** the result is "not checked" and no request is made.
3. **Given** Crossref fails or times out, **When** a DOI is checked, **Then** the task still
   succeeds and the result is "not checked".
4. **Given** a web hit typed "unknown" or "web" whose DOI Crossref knows as a journal article or a
   preprint, **When** the check succeeds, **Then** the source's type is set from Crossref's record.
5. **Given** the same DOI cited twice in a run, **When** both citations are recorded, **Then**
   Crossref is asked once.

---

### User Story 5 - Reviews weigh evidence strength (Priority: P2)

A full or deep review says how strong the evidence for and against the hypothesis is, giving less
weight to preprints and web pages than to peer-reviewed work, and no weight to retracted work.

**Why this priority**: Labels inform the scientist; the review also needs to use them so weak
evidence does not carry a hypothesis through the tournament.

**Independent Test**: Run a full review with a scripted model answer and check the stored review
carries the evidence strength and the prompt shows each source's type and retraction flag.

**Acceptance Scenarios**:

1. **Given** a full or deep review, **When** it is written, **Then** it records an evidence
   strength of strong, moderate, weak or none, and the critique explains it.
2. **Given** sources offered to a reviewing or generating agent, **When** they are shown to the
   model, **Then** each shows its type, and retracted ones are marked as retracted.
3. **Given** an initial review, a scientist's review or a review from before this feature, **When**
   it is shown, **Then** it has no evidence strength and nothing is shown for it.
4. **Given** a full or deep review, **When** it is shown in the web UI, the command line or the
   export, **Then** its evidence strength is shown.

### Edge Cases

- A scholarly search fails or finds nothing and the model has no web search: the step continues
  with what it has, as today (hypotheses may lack grounding and are reviewed accordingly).
- Built-in web search configured as both source and fallback: refused at configuration time, as
  today.
- A web search hit links to a DOI address: its DOI is taken from the address, so it is checked.
- Two services return the same work under different addresses but the same DOI: one source.
- A DOI check result arrives for a source that is no longer cited: the result is still stored on
  the source; it does no harm.
- The contact address for Crossref's polite access is not configured: requests are sent without
  one.
- OpenAlex refuses a request because its daily allowance without a key is used up: OpenAlex counts
  as a failed service for that search and the other services' hits are returned.
- A fully on-premises configuration (local corpus, on-premises models): no request is made to any
  scholarly service or to Crossref.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The default literature source MUST be the scholarly APIs. When the literature fallback
  is not configured, it MUST be built-in web search for the scholarly source, the scholarly source
  for built-in web search (as today), and none for a local corpus.
- **FR-002**: When the source is not built-in web search and the fallback is built-in web search,
  an agent whose model has built-in web search MUST be offered web search for the rest of a step
  once a scholarly search in that step fails or returns no hits, and the run's event log MUST record
  that the fallback was used.
- **FR-003**: When the fallback is built-in web search but an agent's model lacks it, planning MUST
  note that the fallback is unavailable for that agent and MUST NOT refuse the run for that reason.
- **FR-004**: A configuration that sets the source to built-in web search MUST behave as before this
  feature. Built-in web search MUST NOT be both source and fallback.
- **FR-005**: Every stored source MUST carry a type: peer-reviewed, preprint, web, local or unknown,
  and a retracted flag. Sources recorded before this feature read as unknown and not retracted.
- **FR-006**: The scholarly source MUST label Europe PMC hits as preprint when Europe PMC marks them
  as preprints and peer-reviewed otherwise, flag those it lists as retracted publications, label
  arXiv hits as preprints, and label OpenAlex hits from their work type and host (journal or
  conference: peer-reviewed; preprint type or repository only: preprint; otherwise unknown) and flag
  those it marks as retracted.
- **FR-007**: Built-in web search hits MUST be labelled web, unless the address belongs to a fixed
  list of recognised preprint servers (preprint) or scholarly publishers and indexes (peer-reviewed),
  or carries a DOI with a known preprint prefix (preprint). Local corpus hits MUST be labelled local.
- **FR-008**: The scholarly source MUST query OpenAlex in addition to Europe PMC and arXiv, share
  the result limit fairly between the services, return each work once when services return the same
  DOI, and keep returning hits from the services that answer when one fails.
- **FR-009**: Sources MUST record their DOI where one is known (from the service's metadata or a
  DOI address), and the search service that returned them.
- **FR-010**: When a hypothesis or a review cites a source with a DOI and DOI checks are on, the
  system MUST check the DOI against Crossref and record on the source one of: verified (a record
  exists and its title matches), mismatch (a record exists with a different title), not found, or
  not checked (no DOI, checks off, or the check failed). A failed check MUST NOT fail the task.
  Each DOI MUST be checked at most once per run.
- **FR-011**: A successful DOI check MUST set the type of a source labelled web or unknown from
  Crossref's record type (journal article, proceedings article, book chapter: peer-reviewed; posted
  content: preprint).
- **FR-012**: DOI checks MUST be on by default when the literature source or fallback reaches the
  network (scholarly APIs or built-in web search) and off when only a local corpus or no literature
  is configured; the configuration MUST be able to turn them on or off explicitly.
- **FR-013**: A contact address for Crossref's polite access MAY be configured; it MUST be empty by
  default, MUST NOT be hard-coded, and when empty no contact address is sent. An OpenAlex API key
  MAY be supplied through an environment variable named in the configuration; it MUST NOT be stored
  in run records, logs or exports, and without it OpenAlex is queried without a key.
- **FR-014**: Sources shown to a model (search results, retrieved sources, sources a parent cites)
  MUST show each source's type, and mark retracted sources as retracted.
- **FR-015**: Full and deep reviews MUST record an evidence strength (strong, moderate, weak or
  none), except in a run without literature search (specs/008 FR-005). Their prompts MUST ask the model to judge evidence strength, to weigh peer-reviewed work
  above preprints and web pages, and to give no weight to retracted work. The prompt versions MUST
  change so provenance shows which prompt produced each review.
- **FR-016**: Wherever a hypothesis's sources are listed (web UI, `hypotheses show`, Markdown and
  JSON export), each source MUST show its type, its retraction flag when set, and its DOI check
  result when it was checked. Wherever a full or deep review is shown, its evidence strength MUST
  be shown when recorded.
- **FR-017**: Workspaces and runs recorded before this feature MUST open, resume, show and export
  without a migration.
- **FR-018**: The model configuration check MUST show, per literature agent, its literature source
  and its web search fallback (used, or unavailable for that model).

### Key Entities

- **Source** (extends the 001 SourceRecord): adds type (peer-reviewed, preprint, web, local,
  unknown), retracted flag, DOI (optional), DOI check result (verified, mismatch, not found, not
  checked) and the service it was retrieved from.
- **Review** (extends the 001 Review): adds evidence strength (strong, moderate, weak, none;
  absent on reviews without a literature judgement).
- **Literature settings** (extends the 001 run configuration): the default source changes, the
  fallback's default depends on the source, and two settings are added: DOI checks (on, off or
  automatic) and a contact address (empty by default).

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: With default settings, every literature search in a run goes to the scholarly
  services first; web search is used only in steps where a scholarly search failed or found nothing.
- **SC-002**: 100% of sources shown with a hypothesis in the web UI, the command line and the export
  show a type, and every retracted source is marked as retracted.
- **SC-003**: Every cited source with a DOI has a DOI check result after the citing task completes,
  with at most one check per DOI per run, and a Crossref outage fails no task.
- **SC-004**: Every full and deep review written after this feature records an evidence strength.
- **SC-005**: A workspace recorded before this feature opens, shows and exports with no errors and
  no manual step.
- **SC-006**: A fully on-premises configuration makes no request to any scholarly service or to
  Crossref.

## Assumptions

- "Peer-reviewed" means published in a journal or conference proceedings as reported by the
  service; Europe PMC's non-preprint records are treated as peer-reviewed even though a few are
  editorials or letters. The label is a guide for the scientist, not a guarantee.
- The recognised preprint servers, publishers and DOI prefixes are a short fixed list in code,
  extended by later changes as needed; it is not configurable in this feature.
- A title "matches" when nearly all words of the Crossref title appear in the stored source title,
  ignoring case and punctuation, because stored titles may carry a journal and year suffix.
- Crossref is used only for checking, never for search, because its search relevance is weak.
- Ranking and the tournament do not read source types or evidence strength directly; they see them
  through the review text and verdicts. Using citation counts or impact factors is out of scope.
- Semantic Scholar, PubMed and CORE are left for later changes.
- The hosted team deployment (specs/003) has no outbound allow-list, so the two new hosts
  (`api.openalex.org`, `api.crossref.org`) need no deployment change.
