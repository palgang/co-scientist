# Feature Specification: Model Gateway on Vertex AI with a Region Allow-List

**Feature Branch**: `claude/project-thread-bgzfcd`

**Created**: 2026-12-20

**Status**: Draft

**Input**: GitHub issue #24 (workstream A of epic #23): "Route model calls through GCP (Vertex) with a
region allow-list and per-model opt-in for non-EU, with capability profiles and cost recording."
Decisions from the epic's discussion: the gateway is GCP-managed (Vertex AI, confirmed
2026-12-20); any model available in GCP should be reachable, including non-EU ones. EU processing is
a preference, not a hard constraint (requester, 2026-12-20): the shipped configuration uses EU
locations, every call records where it ran, and refusing non-EU routes is an opt-in policy an
administrator can switch on later.

## Context

Today each model profile points at its own provider endpoint, and nothing stops a profile from
sending research goals to any region. Workstream A makes one GCP-managed gateway (Vertex AI) the
place every model call goes in a team deployment, adds a region policy that keeps data in the EU by
default, and records where each call was processed. It is useful on its own, from the CLI, before the
hosted deployment of workstream B exists.

Glossary used in this spec:

- **Gateway**: the GCP-managed model service (Vertex AI) of one GCP project, reached with that
  project's service identity. It serves Claude and the other models GCP offers.
- **Route**: one model profile's path through the gateway: the model, the publisher that serves it,
  and the location (a region, an EU multi-region, or a global endpoint) the call is sent to.
- **Region policy**: the deployment's rule for which locations a route may use.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Use several GCP models for different agents through one gateway (Priority: P1)

An administrator configures Co-Scientist with one GCP project. They assign Claude to the Reflection
and Ranking agents and a different GCP-hosted model (for example Gemini or an open model from the
Model Garden) to Generation and Proximity. Every call reaches its model through the gateway using
the deployment's service identity, with no per-provider API keys.

**Why this priority**: This is the outcome the issue asks for. Without it, nothing else in the
workstream has anything to govern.

**Independent Test**: With a local stub gateway that imitates both the Claude route and the
OpenAI-compatible route, configure two gateway profiles, assign them to different agents, run a
short run and check that every call went to the stub, used the identity token rather than an API
key, and recorded provider, model and location.

**Acceptance Scenarios**:

1. **Given** a configuration whose profiles all name the gateway and one GCP project, **When** the
   scientist runs `co-scientist models check`, **Then** each agent's resolved model, its route
   (publisher and location), its capabilities and fallbacks, and whether the route answers are shown.
2. **Given** gateway profiles for Claude and for a non-Claude model, **When** a run executes,
   **Then** each agent's calls go to its assigned model through the gateway and succeed.
3. **Given** a gateway profile, **When** its credentials are resolved, **Then** they come from the
   environment's standard Google credential chain (a service identity in GCP, a user login on a
   workstation), and no key is read from, or written to, the configuration, run records or logs.

---

### User Story 2 - Prefer the EU, and be able to enforce it later (Priority: P2)

The team prefers its research goals and hypotheses to be processed in the EU but has no hard
constraint today. The shipped configuration uses EU locations. An administrator who later needs a
guarantee switches on a region policy, which refuses non-EU routes except models they allow-list
one at a time.

**Why this priority**: EU is a preference, so the default deployment does not depend on the
policy; it is cheap to build now and avoids retrofitting enforcement later.

**Independent Test**: With the policy switched on, configure a profile whose location is outside the
EU and check that `models check` and `run start` both refuse it with a message naming the profile,
the model and the location. Add that model to the administrator's allow-list and check that it is
accepted, marked as non-EU, and that a run using it says so in its provenance.

**Acceptance Scenarios**:

1. **Given** the region policy is switched on, **When** a profile's route uses a location outside the EU,
   including a global endpoint that may process anywhere, **Then** the configuration is refused
   before any model call, with an error naming the profile, model and location.
2. **Given** an administrator has allow-listed one model at one non-EU location, **When** a profile
   uses exactly that model and location, **Then** it is accepted and every listing of it marks it as
   non-EU; any other non-EU route is still refused.
3. **Given** a run in which any call used a non-EU route, **When** the scientist views or exports
   the run, **Then** the run and each affected hypothesis's provenance show that non-EU processing
   occurred and which model and location it used.
4. **Given** a region policy, **When** someone tries to relax it through a per-run option or an
   environment flag meant for development, **Then** the relaxation is ignored: only the
   deployment's administrator configuration can change the policy.

---

### User Story 3 - Know what each call cost and where it ran (Priority: P2)

The team has a small monthly spend ceiling. The scientist and administrator need to see, for every
call, which provider, model and location handled it, how many tokens it used, and what it cost, or
that its cost is unknown.

**Why this priority**: Budget enforcement (workstream B) depends on these records, and FR-026 of the
hypothesis engine already requires them; this extends them to the gateway.

**Independent Test**: Make calls through the stub gateway to a model with a configured price and
to one without; check the call log shows provider, model, location and token counts for both, a
cost for the first and "unknown" for the second, and that token and time budgets still stop the run.

**Acceptance Scenarios**:

1. **Given** a gateway call, **When** it completes or fails, **Then** the call log records agent,
   task, provider, publisher, model as requested and as served (when the gateway reports it),
   location, token usage, duration, outcome and cost (or unknown).
2. **Given** a model without a known price, **When** a run uses it, **Then** token and wall-clock
   budgets still apply, cost is reported as unknown, and the number of unpriced calls is reported.
3. **Given** a gateway price premium for regional or multi-region endpoints, **When** a profile
   declares it, **Then** the recorded cost includes it.

---

### User Story 4 - Every routed model works with every agent it is assigned to (Priority: P2)

Models behind the gateway differ in what they can do (structured output, tool calling, built-in
web search, context size). The scientist should be able to assign any of them to any agent and get
a working run, with documented fallbacks, or a clear refusal before the run starts.

**Why this priority**: The constitution forbids depending on a capability only one provider offers;
the gateway makes many more models reachable, so capability profiles must be explicit.

**Independent Test**: For each shipped gateway profile example, run the existing capability check
against each agent's needs and confirm it either resolves a fallback or refuses with the documented
message (exit code 5).

**Acceptance Scenarios**:

1. **Given** a gateway profile, **When** it does not declare capabilities, **Then** conservative
   defaults apply and `models check` shows which fallbacks agents will use.
2. **Given** shipped example profiles for Claude and at least one non-Claude gateway model, **When**
   the check runs, **Then** every agent can run on each of them, using fallbacks where needed.

### Edge Cases

- A profile omits the location: the configuration is refused rather than guessing a default region,
  so no call can silently leave the EU.
- A location is an EU multi-region ("eu"): it counts as EU. A global endpoint counts as non-EU
  because it may process outside the EU.
- The gateway serves a different model version than requested: the served model is recorded next
  to the requested one.
- The gateway returns no token usage: the call is recorded with usage unknown and counted as
  unpriced; token budgets count what is known and the run report says some usage was unreported.
- The service identity lacks permission or the model is not enabled in the project: `models check`
  reports the route as failing with the gateway's reason, without printing credentials.
- Quota or rate-limit errors: retried with the existing backoff, then the task fails and the run
  continues or stops as the supervisor's rules already define.
- An allow-list entry names a model at an EU location: it is accepted and has no effect.
- A non-gateway profile (direct Anthropic, a self-hosted server) is configured in a deployment with
  a region policy: it is refused unless its host is listed as an EU or allow-listed endpoint, so the
  policy cannot be sidestepped by leaving the gateway.

## Requirements *(mandatory)*

### Functional Requirements

**Gateway routing**

- **FR-A01**: A model profile MUST be able to name the GCP gateway as its endpoint, with a GCP
  project and a location, for Claude models and for non-Claude models GCP serves.
- **FR-A02**: Gateway calls MUST authenticate with the environment's standard Google credential
  chain. Gateway profiles MUST NOT take an API key, and credentials MUST NOT appear in configuration,
  run records, the call log or log output.
- **FR-A03**: All agents MUST reach gateway models through the existing provider interface, so
  agents and the supervisor are unchanged and tests can use `FakeModelProvider`.
- **FR-A04**: `co-scientist models check` MUST show, for each profile, its route (publisher, model,
  location), its region classification (EU or non-EU), its capabilities and fallbacks, and whether
  the route answers.

**Region policy**

- **FR-A05**: The configuration MUST support a region policy. When present it MUST classify every
  route's location as EU or non-EU; EU means an EU region or the EU multi-region. Global and all other
  locations are non-EU.
- **FR-A06**: Under the policy, a route to a non-EU location MUST be refused before any model call,
  at `models check` and at `run start`, with an error naming the profile, model and location, unless
  an administrator allow-list entry names that model at that location.
- **FR-A07**: The policy MUST also apply to non-gateway profiles: their endpoint host must be listed
  as EU, or allow-listed, or they are refused.
- **FR-A08**: The policy MUST be set only in the deployment's administrator configuration; per-run
  options, scientist input and development flags MUST NOT relax it.
- **FR-A09**: A run that made any call over a non-EU route MUST record this in its run record and
  in the provenance of every hypothesis produced with such a call, and exports MUST show it.
- **FR-A10**: A deployment with no region policy (today's CLI default) MUST behave as it does now,
  with locations still recorded where known.

**Recording and cost**

- **FR-A11**: Every call MUST record provider, publisher, requested model, served model when
  reported, location and region classification, in addition to what FR-022 and FR-026 already
  require.
- **FR-A12**: Cost MUST be computed from the profile's price, including any declared endpoint
  premium, or reported as unknown; budgets MUST keep applying to calls with unknown cost or usage.

**Capabilities**

- **FR-A13**: Gateway profiles MUST declare capabilities like any other profile; undeclared ones MUST
  default conservatively, and the pre-run check (FR-025) MUST apply unchanged.
- **FR-A14**: The repository MUST ship example gateway configurations for Claude and at least one
  non-Claude GCP model with capability profiles, in which every agent can run.

**Unchanged guarantees**

- **FR-A15**: Safety screening of goals and hypotheses, unverified labelling and provenance MUST
  behave exactly as before for gateway models; the region policy is not a safety control and MUST
  NOT weaken one.
- **FR-A16**: The test suite MUST stay offline, using `FakeModelProvider` and a local stub gateway.
  Tests that call the real gateway MUST be marked `live` and stay opt-in.

### Key Entities

- **Gateway route**: a profile's publisher, model, project and location, with its region
  classification.
- **Region policy**: whether a policy is active, the EU location set, and the administrator's
  allow-list of non-EU model and location pairs.
- **Model call record** (extended): adds publisher, served model, location and region
  classification to the existing record.
- **Run record** (extended): adds whether any non-EU processing occurred and which routes did it.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-A01**: A team can assign at least two different GCP-served models, one Claude and one not,
  to different agents and complete a run with no API key configured.
- **SC-A02**: Under the default policy, 100% of configurations with a non-EU, non-allow-listed route
  are refused before any model call is made.
- **SC-A03**: 100% of recorded calls show provider, model, location and either a cost or "unknown".
- **SC-A04**: Every agent can run on every shipped example gateway profile, using fallbacks where
  needed.
- **SC-A05**: The offline test suite passes with no network access and no credentials.

## Assumptions

- "One gateway" means Vertex AI in one GCP project, reached with one service identity, not one
  literal URL: Claude on Vertex answers on its own publisher route, and other models on Vertex's
  OpenAI-compatible route. (Asked in the project thread; if a single URL is required, a routing
  service and a Complexity Tracking entry are added.)
- "Any model available in GCP" means models Vertex AI serves as managed, pay-per-use APIs. Models a
  team would have to deploy on its own GPU endpoint are out of scope, because they bill while idle.
- The EU location set is the EU member-state Vertex regions plus the EU multi-region. Exact model
  availability per location changes over time and is checked in research, not fixed here.
- Model prices are configured per profile, in USD like the existing built-in Claude prices.
- The administrator configuration is the deployment's configuration file (workstream B decides
  where it is stored and who may edit it).

## Out of Scope

- Hosting, the web UI, team sign-in and budgets across runs (workstreams B and C).
- Models outside GCP, self-deployed GPU endpoints, new agents and ranking changes.
- Changing the CLI's default provider.
