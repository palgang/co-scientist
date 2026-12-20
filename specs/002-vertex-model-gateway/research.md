# Research: Model Gateway on Vertex AI with a Region Allow-List

Decisions for [plan.md](./plan.md). Facts marked **verified** were checked against vendor
documentation on 2026-12-20; facts marked **to verify** could not be checked from the planning
environment (Google's `docs.cloud.google.com` was not reachable) and are re-checked during the
opt-in live test (T030 in [tasks.md](./tasks.md)) before deployment.

## R0. How strict the EU preference is

**Decision**: EU is a preference (requester, 2026-12-20: "no hard constraints at the moment ... make
it work first and tighten it up later"). The shipped example uses EU locations and every call
records its location. The region policy is built but opt-in: it is off unless the deployment's
configuration has a `[region_policy]` table.

## R1. Which GCP-managed gateway

**Decision**: Vertex AI in the team's GCP project is the gateway. It is reached through the two
existing adapters: `anthropic` with `platform = "vertex"` for Claude, and `openai_compatible` with
`platform = "vertex"` for every other Vertex-served model (Gemini and Model Garden partner and open
models offered as managed APIs).

**Rationale**: Vertex AI is pay-per-token with no fixed fee for managed models, uses the project's
IAM and billing, and needs no service of our own, so it adds nothing to idle cost and needs no
Complexity Tracking entry. Claude on Vertex answers only on Anthropic's own `:rawPredict` route
(**verified**, Claude on Google Cloud docs); other models answer on Vertex's OpenAI-compatible
Chat Completions route under `/endpoints/openapi` with `publisher/model` IDs such as
`google/gemini-…` (**verified** from community and third-party docs; exact model list **to
verify**). Both adapters already exist, so the change is configuration, authentication and policy.

**Alternatives considered** (from the epic's comparison):

| Option | Idle cost | Why not chosen |
|---|---|---|
| Apigee in front of Vertex | Fixed monthly fee, far above a low double-digit budget | Cost |
| API Gateway or Cloud Endpoints | Per call | No model routing, usage normalisation or token accounting; we would build those |
| LiteLLM (or similar) on Cloud Run | Scales to zero, but needs a database for keys and budgets | Not GCP-managed; adds a service and a store (Principle VII) |
| One routing service of our own giving a single URL | Scales to zero | Only needed if a single literal URL is required; asked in the project thread, not assumed |

## R2. Locations and the EU classification

**Decision**: A route's location is the Vertex location string in its profile. Classification:

- EU: `eu` (the EU multi-region) and the GCP regions in EU member states: `europe-west1` (Belgium),
  `europe-west3` (Frankfurt), `europe-west4` (Netherlands), `europe-west8` (Milan), `europe-west9`
  (Paris), `europe-west10` (Berlin), `europe-west12` (Turin), `europe-north1` (Finland),
  `europe-north2` (Stockholm), `europe-southwest1` (Madrid) and `europe-central2` (Warsaw). An
  administrator can add a new EU region with `region_policy.extra_eu_locations`.
- Non-EU: `global`, `us`, and every other location, including European regions outside the EU such
  as `europe-west2` (London) and `europe-west6` (Zurich). The EU set is an explicit list, never a
  `europe-*` prefix match, so an unknown region is refused rather than assumed to be EU.

**Rationale**: The `eu` multi-region "sends requests to any region in the European Union"
(**verified**, Claude on Google Cloud docs). The global endpoint "goes to any region with available
capacity", so it cannot be EU. An explicit list fails closed for unknown regions.

**Notes**: Claude regional endpoints serve Sonnet 4.6 and earlier only; newer Claude models in the EU
use `eu` (**verified**). Multi-region and regional Claude endpoints cost 10% more than global
(**verified**); profiles declare this with `pricing.endpoint_premium` (see R5).

## R3. Hosts the policy must recognise

**Decision**: The gateway host is derived from the location, never configured by hand:
`aiplatform.googleapis.com` for `global`, `aiplatform.{eu|us}.rep.googleapis.com` for multi-regions,
`{region}-aiplatform.googleapis.com` for regions (**verified** for Claude; the OpenAI-compatible
route uses the same hosts, **to verify** for `eu`). A gateway profile that also sets `base_url` is
refused under a region policy, so a hand-written URL cannot disagree with the declared location.
Non-gateway profiles are classified by host through `region_policy.eu_hosts` (FR-A07).

## R4. Authentication without keys

**Decision**: Both Vertex routes use Google Application Default Credentials (ADC): the attached
service account on GCP, `gcloud auth application-default login` on a workstation. For the
OpenAI-compatible route, a small credential helper refreshes the OAuth access token (valid about one
hour, **verified** from community docs) before each request and passes it as the bearer token; the
token is never stored, logged or recorded. A gateway profile with `api_key_env` is refused.

**Dependency**: `google-auth` is needed by both `anthropic[vertex]` and the helper. It is added as an
optional `vertex` extra (`uv add --optional vertex "anthropic[vertex]"`), so CLI users who do not use
Vertex install nothing new. Flagged as a sensitive change (dependencies, credentials).

**Alternatives**: API keys for Vertex (Express mode) — rejected: keys are secrets to manage and the
spec requires service identities. A long-lived token in an environment variable — rejected: expires
within an hour, so multi-hour runs fail.

## R5. Cost recording

**Decision**: Cost is computed from the profile's `pricing`, multiplied by `1 + endpoint_premium`
when set. Built-in Claude prices stay global-endpoint list prices, so an `eu` Claude profile must set
`endpoint_premium = 0.10` (the shipped example does). Non-Claude models have no built-in price:
cost is unknown unless the profile sets one (FR-026 unchanged). Vertex returns token usage in both
routes; when it does not, the call is recorded with usage unknown (`usage_reported = false`) and counted
as unpriced.

## R6. Capabilities and fallbacks per route

**Decision**:

- Claude on Vertex: as the Anthropic adapter default, except built-in **web fetch is not supported on
  Vertex** (**verified**: "Server-side tools: code execution, web fetch" unsupported). The adapter drops
  the `web_fetch` built-in on `platform = "vertex"` and records it in `dropped_settings`; built-in web
  search remains (**verified** supported).
- OpenAI-compatible route on Vertex: the conservative `openai_compatible` defaults (JSON mode, tool
  calling on, no built-in search, 32k context) unless the profile declares more. The shipped Gemini
  example declares its real context window and `json_mode`; literature falls back to client tools
  as today.

## R7. Where the policy lives and who can change it

**Decision**: A `[region_policy]` table in `co-scientist.toml`. The CLI reads the file the operator
controls; workstream B mounts the deployment's file read-only into the worker and the API from the
administrator-managed configuration, so members cannot change it. No CLI flag, run option or
environment variable relaxes the policy (FR-A08). With no `[region_policy]` table, behaviour is
unchanged (FR-A10).

## R8. Recording non-EU processing in runs and provenance

**Decision**: `ModelCallRecord` gains `publisher`, `requested_model`, `location`, `region_class` and
`usage_reported`. `Provenance` gains `location` and `region_class` from the call that produced the
hypothesis. The run's non-EU status is derived from its call records (`status` and export show it),
rather than stored twice. All new fields are optional with defaults, and records are stored as JSON,
so existing workspaces load unchanged and no schema version bump is needed (documented in
[data-model.md](./data-model.md)).

## Sources

- [Claude Models on Google Cloud (Google managed)](https://platform.claude.com/docs/en/build-with-claude/claude-on-vertex-ai)
- [Multi-region endpoints for Claude on Vertex AI](https://cloud.google.com/blog/products/ai-machine-learning/multi-region-endpoints-for-claude-available-on-vertex-ai)
- [Using Vertex AI with OpenAI-compatible endpoints](https://discuss.google.dev/t/using-vertex-ai-with-openai-compatible-endpoints-and-enforcing-us-only/326085)
- [Vertex AI OpenAI-compatible endpoint with an agent runtime](https://discuss.google.dev/t/using-vertex-ai-s-openai-compatible-endpoint-with-a-simple-agent-runtime/338152)
- [Vertex AI auth and credentials for OpenAI libraries](https://blevinscm.github.io/genai-docs/migrate/openai/auth-and-credentials)
