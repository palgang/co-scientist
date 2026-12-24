# Feature Specification: Per-run, per-agent model selection

**Feature Branch**: `claude/project-thread-0l89ah` (drafted as 008 on `claude/issue-55-20261224-1747`; renumbered because open PR #48 already uses 008)

**Created**: 2026-12-24

**Status**: Implemented, pending acceptance

**Input**: GitHub issue #55, "Configuration of the Gemini models per agent for each run", refined in the issue comments. Decisions: the allow-list is a new admin-edited setting with an admin screen; the embedding model is not configurable; the safety screen must not conflict with constitution Principle III; the local CLI/workspace gets an equivalent; the choice is per run only.

## Clarifications

### Session 2026-12-24 (settled while planning, from issue #55)

- Q: Where does the CLI find the allow-list, which lives in the deployment's admin settings? → A: In the team store named by `CO_SCIENTIST_HOSTED_STORE`, the variable the hosted commands already use. When it is set, the allow-list applies exactly as on the web (an empty list allows no choice). When it is not set, the CLI is a standalone installation without an allow-list, and any chat profile of the local configuration may be assigned, as today.
- Q: Does `--default-model` change the safety model? → A: No. Today it does when `[agents.safety]` is not set. The safety agent keeps the configured model whatever the option says.
- Q: Which "default model in effect" is recorded, given that a deployment can set defaults per agent? → A: Both: the deployment-wide default, and the profile each assignable agent resolves to by default.
- Q: What if a profile is redefined under the same name while a run is under way? → A: The run keeps the definition it was planned with (FR-016). Only the region policy is always the deployment's current one (spec 002, FR-A08).
- Q: Do existing responses already meet "no keys, project identifiers or endpoints"? → A: No. The JSON export contains the run's full model profiles, and a failed run's status message can quote a provider error naming the project or URL. FR-017 covers both.

### Session 2026-12-24 (requested by the maintainer after the first implementation)

- Q: Must an administrator write every Gemini model into the deployment's configuration file before it can be allowed? → A: No. All Gemini models that can do the agents' work are on the administrator's list, from a catalogue shipped with the application (FR-019 to FR-022). The administrator still decides which of them members see.
- Q: Which Gemini models are "all possible"? → A: Every text chat model Google serves on Vertex, preview and restricted-access ones included and marked. Not included: image, video, live audio, speech, embedding, robotics and computer-use models, the cyber variants (separate allow-listed programmes), models already retired, and models without a published model ID.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Choose a model for each agent when starting a run (Priority: P1)

A team member starting a run in the web UI sees a "Models" section on the new-run form with one selector for each configurable agent (supervisor, generation, reflection, ranking, proximity, evolution, meta-review). Each selector offers only the models the admin has allowed and defaults to the deployment default. The member picks, for example, a stronger model for generation and a cheaper one for ranking, and starts the run.

**Why this priority**: This is the request itself. Without it nothing else delivers value.

**Independent Test**: With an allow-list of two models configured, start a run choosing a different model for one agent. The run record shows that choice, and the agent's model calls use that model while the other agents use the default.

**Acceptance Scenarios**:

1. **Given** an allow-list with several models, **When** a member opens the new-run form, **Then** each configurable agent has a selector listing exactly the allowed models, preselected to the deployment default.
2. **Given** a member chooses model B for generation only, **When** the run starts, **Then** generation uses B and every other agent uses its deployment default.
3. **Given** a member leaves every selector at its default, **When** the run starts, **Then** the run behaves exactly as it does today.
4. **Given** a selected model lacks a capability the agent needs, or breaks the region policy of spec 002 (FR-A06), **When** the member submits, **Then** the form shows an inline error naming the agent and the reason, and no run starts.
5. **Given** a submitted choice names an unknown agent or a model not on the allow-list, **When** the request reaches the server, **Then** it is refused with a clear message even if the form was bypassed.

---

### User Story 2 - Admin manages the allowed models (Priority: P1)

An admin opens a new admin screen, sees the model profiles the deployment offers, and chooses which of them members may select. The list is a new key in the admin settings. Only Gemini models can be offered. The admin cannot create or edit model profiles, endpoints or keys there.

**Why this priority**: The picker in Story 1 has nothing to offer until an admin can define the allow-list.

**Independent Test**: As an admin, remove a model from the allow-list and confirm it disappears from the new-run form. As a non-admin, confirm the screen and its API are refused.

**Acceptance Scenarios**:

1. **Given** an admin, **When** they open the screen, **Then** they see each eligible Gemini profile with its label, a capabilities summary and whether its price is known, and can toggle it allowed or not.
2. **Given** an admin saves a change, **When** a member next opens the form, **Then** the form reflects it.
3. **Given** a non-admin member, **When** they try to view or change the allow-list, **Then** access is refused.
4. **Given** the allow-list is empty or unset, **When** a member opens the form, **Then** no selectors are offered and runs use deployment defaults.
5. **Given** a model is removed from the allow-list while a run that uses it is paused or running, **When** the run continues, **Then** it keeps the models it was started with.

---

### User Story 3 - The choice sticks for the whole life of the run (Priority: P2)

The assignment is saved with the run and applied on every work segment, including after pause, resume and a worker restart. The run detail shows the configured assignment. Cost and budget figures use the chosen models' pricing; a model with no known price keeps today's "unknown price" handling.

**Why this priority**: Without persistence, a restart silently changes the models behind a run's results.

**Independent Test**: Start a run with a non-default model for one agent, pause it, restart the worker, resume it, and confirm later calls still use the chosen model and the run detail still shows it.

**Acceptance Scenarios**:

1. **Given** a run with a chosen assignment, **When** it is paused and resumed or the worker restarts, **Then** every later segment uses the same assignment.
2. **Given** a run with a model of unknown price, **When** costs are reported, **Then** they are flagged as unknown exactly as today and the budget rules still apply.
3. **Given** the deployment's default model changes after a run starts, **When** the run continues, **Then** agents the member left at default use the default recorded when the run started.

---

### User Story 4 - Same capability from the local CLI and workspace (Priority: P2)

A user of the local CLI can assign a model per agent for one run (the CLI already has `--model AGENT=PROFILE` and `--default-model`). The CLI uses the same agent list, the same validation and, where an allow-list is configured, the same allow-list, so both entry points give the same accept or refuse answer for the same assignment.

**Why this priority**: The request asks for an equivalent; most of the mechanism already exists, so this is alignment.

**Independent Test**: Submit the same assignment through the CLI and the web API. Both accept it, or both refuse it with the same reason.

**Acceptance Scenarios**:

1. **Given** a valid assignment, **When** it is given to the CLI, **Then** the run uses it and the workspace records it.
2. **Given** an assignment the web UI would refuse, **When** it is given to the CLI, **Then** the CLI refuses it with the same reason.

---

### User Story 5 - The safety screen cannot be weakened per run (Priority: P1)

The safety agent is not selectable per run. Goal screening and hypothesis screening always use the deployment's configured safety model, and there is no option, flag or API field that lets a run choose a different one or skip the screen.

**Why this priority**: Constitution Principle III forbids safety checks that can be bypassed through configuration.

**Independent Test**: Submit an assignment naming the safety agent through the web API and the CLI. Both are refused, and a run started without it still screens its goal and hypotheses.

**Acceptance Scenarios**:

1. **Given** the new-run form, **When** a member opens it, **Then** no selector is shown for the safety agent, which is shown as fixed.
2. **Given** a request that assigns a model to the safety agent, **When** it reaches the web API or the CLI, **Then** it is refused with a message naming the safety agent.
3. **Given** any run, **Then** the goal and the hypotheses are screened by the deployment's safety model.

---

### User Story 6 - Every Gemini model is on the administrator's list (Priority: P1)

An admin opens the allowed-models screen of a deployment whose configuration defines one Gemini profile. The screen lists that profile and every other Gemini chat model, each with its capabilities, whether its price is known, and what an admin should know first (preview, announced retirement, processed outside the EU, access needed from Google). The admin ticks all or some of them and members can choose them, with no change to the configuration file.

**Why this priority**: Without it the choice is as short as the configuration file.

**Independent Test**: With one Vertex profile configured, allow a model that is not in the configuration and start a run with it. Its calls use that model in the deployment's own project.

**Acceptance Scenarios**:

1. **Given** a deployment with a Vertex profile, **When** an admin opens the screen, **Then** every catalogue model is listed once, and a model the configuration already defines appears only as configured.
2. **Given** an allowed catalogue model, **When** a member starts a run with it, **Then** the run uses and records it like a configured profile, through pause and restart.
3. **Given** an EU region policy, **When** an admin opens the screen, **Then** models not served in the EU cannot be ticked, and the screen names them and says why.
4. **Given** a run that does not choose a catalogue model, **Then** its configuration and budget handling are the same as without the catalogue.

---

### Edge Cases

- The configuration has a profile named like a catalogue model but for another model: the configured profile keeps the name, and the catalogue entry is not offered.
- The deployment has no Vertex profile: there is no project to call the catalogue models in, so only configured Gemini profiles are offered.
- The project has no access to a catalogue model, or Google has retired it since: the calls fail and the run reports the error, as for any unavailable model. The application does not ask Google which models the project can use.

- A model on the allow-list is later removed from the deployment's model profiles: it is not offered, and a new run naming it is refused. A run already started keeps its saved assignment.
- A model is retired by its provider mid-run: the run fails with the same reported error as any model failure today. It does not switch models silently.
- Two members submit at the same moment while an admin edits the allow-list: each submission is validated against the list as it stood at that request.
- The same model is chosen for every agent: allowed.
- A request with an empty or absent assignment: equals all defaults.
- The embedding model and the similarity setting are never part of an assignment; a request naming them is refused as an unknown agent.
- The member's browser never receives keys, project identifiers or endpoints; the picker data carries only a profile name, label, capability summary and price-known flag.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The new-run form MUST show one model selector for each of the supervisor, generation, reflection, ranking, proximity, evolution and meta-review agents, preselected to the deployment default.
- **FR-002**: Each selector MUST offer only the models on the admin-managed allow-list, and members MUST NOT be able to type a free-form model identifier.
- **FR-003**: Starting a run MUST accept an optional per-agent assignment. Omitted agents MUST use the deployment default.
- **FR-004**: The system MUST refuse, before any model call, an assignment that names an unknown agent, a model not on the allow-list, a model lacking a capability the agent needs, or a model that breaks the region policy (spec 002, FR-A06). The refusal MUST name the agent and the reason.
- **FR-005**: The web path and the CLI path MUST share one validation so the same assignment gets the same answer in both.
- **FR-006**: The system MUST store the assignment, the deployment-wide default model and each assignable agent's default model in effect at start with the run, and MUST apply them on every work segment, including after pause, resume and worker restart.
- **FR-007**: The run detail MUST show the configured assignment. Per-run overview and hypothesis provenance continue to show the model actually used.
- **FR-008**: Cost and budget accounting MUST use the chosen models' pricing. A model with unknown price MUST keep today's unknown-price handling (Principle VI).
- **FR-009**: The admin settings MUST gain a key holding the allow-list of selectable models, and only admins MUST be able to read it in full or change it. Members MUST be able to read only the picker data (profile name, label, capability summary, price-known flag).
- **FR-010**: A new admin screen MUST let an admin view the eligible Gemini profiles and allow or disallow each. It MUST NOT create or edit profiles, endpoints or credentials.
- **FR-011**: Only Gemini model profiles MUST be eligible for the allow-list.
- **FR-012**: The safety agent MUST NOT be assignable per run through the web UI, the web API or the CLI. Goal and hypothesis screening MUST always use the deployment's configured safety model. This includes the CLI's `--default-model`, which MUST leave the safety agent's model unchanged. No flag may bypass or weaken the screen (Principle III).
- **FR-013**: The embedding model and the similarity setting MUST NOT be part of an assignment.
- **FR-014**: Only the per-run choice MUST be stored. The system MUST NOT remember a member's previous choices as defaults.
- **FR-015**: The CLI MUST accept the per-agent assignment with the same agent names and the same validation as FR-004. When the CLI is connected to a deployment (`CO_SCIENTIST_HOSTED_STORE` is set), it MUST honour that deployment's allow-list.
- **FR-016**: Changing the allow-list or the deployment defaults MUST NOT change the models of a run that has already started, including when a profile is redefined under the same name.
- **FR-017**: Browser-facing responses MUST NOT contain keys, project identifiers or endpoints. This covers the hosted JSON export and status messages that quote provider errors.
- **FR-018**: Adding the feature MUST leave a run with no assignment behaving as it does today, and runs stored before the feature MUST still load and resume.

- **FR-019**: The application MUST ship a catalogue of the Gemini text chat models served on Vertex, as a versioned data file, and MUST offer each to administrators without a configuration entry when the deployment has a Vertex profile. Catalogue models are never allowed for members automatically.
- **FR-020**: A catalogue model MUST run in the deployment's own Vertex project with its existing identity, at the deployment's location if the model is served there, otherwise in the EU multi-region if served there, otherwise on the global endpoint. A profile in the configuration MUST take precedence over the catalogue entry for the same model or name.
- **FR-021**: The region policy MUST apply to catalogue models as to configured ones. One the policy refuses MUST NOT be selectable, and the admin screen MUST name it. Models processed outside the EU, previews, announced retirements and restricted access MUST be marked wherever the model is offered.
- **FR-022**: A run's configuration MUST contain only the catalogue models chosen for that run, so unused ones affect neither its budget reserve nor its region check. Catalogue prices MUST never be below Google's standard list price.

### Key Entities

- **Gemini catalogue**: The shipped list of Gemini models: model ID, locations that serve it, limits, price and a note.

- **Model allow-list**: The set of Gemini model profiles an admin has made selectable. It is part of the admin settings.
- **Model assignment**: A per-run mapping from a configurable agent to a model profile, plus the default model recorded at start. It is part of the run record.
- **Selectable model**: What members see for one allowed model: name, label, capability summary, price-known flag.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A member can set a model for every configurable agent and start a run in under 2 minutes without leaving the form.
- **SC-002**: In 100% of tested runs, every model call of an agent uses the model assigned to it, including calls made after a pause, resume or worker restart.
- **SC-003**: 100% of invalid assignments (unknown agent, model not allowed, missing capability, region violation, safety agent) are refused before any model call, with a message naming the agent and the reason.
- **SC-004**: The web path and the CLI path give the same accept or refuse answer for every assignment in a shared test set.
- **SC-005**: An admin can change the allow-list in under 1 minute, and the next new-run form reflects it.
- **SC-006**: No browser-facing response in the test suite contains a key, project identifier or endpoint.
- **SC-007**: Runs started without an assignment, and runs stored before the feature, produce the same results and cost reporting as before.

## Assumptions

- "Gemini models" means the deployment's Gemini provider profiles and its Vertex-hosted Gemini profiles; the admin screen filters on that.
- The supervisor is selectable, as the issue's agent list includes it, subject to the same capability checks.
- The allow-list lives alongside the other admin-edited team settings and follows their storage and audit conventions; it is not part of the deployment model configuration file.
- Spec 004 listed administration screens as out of scope; this feature adds one narrow admin screen and nothing more.
- The CLI today allows `--model safety=...`. Refusing it (FR-012) is a deliberate behaviour change to align with Principle III, to be flagged in the PR and in the README.
- A "capabilities summary" is derived from the profile's declared capabilities; no new capability data is introduced.
- The catalogue is as current as the release that ships it (checked 2026-12-24); a new model needs a catalogue entry or a configured profile. Prices with two tiers use the higher one.
- Out of scope: asking Google at run time which models a project can use, non-Gemini models in the picker, changing models on a running or paused run, per-agent tuning (temperature, effort, token limits), per-member remembered defaults, and editing model profiles from the UI.
- Sensitive changes to flag in the PR: persisted run record change, new API surface and a new admin setting.
