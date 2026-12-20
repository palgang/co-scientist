# Implementation Plan: Model Gateway on Vertex AI with a Region Allow-List

**Branch**: `claude/project-thread-bgzfcd` | **Date**: 2026-12-20 | **Spec**: [spec.md](./spec.md)

## Summary

Make Vertex AI in the team's GCP project the model gateway, using the adapters that already exist:
`anthropic` with `platform = "vertex"` for Claude and `openai_compatible` with the new
`platform = "vertex"` for every other Vertex-served model, both authenticated with Google
Application Default Credentials and no keys. Add a `[region_policy]` configuration table that
classifies every profile's location as EU or non-EU and refuses non-EU routes before any model call
unless an administrator allow-lists the model at that location. Extend call records and provenance
with publisher, requested model, location and region class, apply an endpoint price premium, and show
non-EU processing in `models check`, `status` and exports. Decisions are in
[research.md](./research.md).

## Technical Context

**Language/Version**: Python 3.12

**Primary Dependencies**: existing `anthropic`, `openai`, `pydantic`, `typer`; new optional extra
`vertex` = `anthropic[vertex]` (brings `google-auth`), added with `uv add --optional vertex`

**Storage**: unchanged SQLite JSON records; new optional fields only, schema version stays 1

**Testing**: pytest with `FakeModelProvider`, a local stub gateway server (extends
`tests/fixtures/stub_servers.py`) for both Vertex routes, a fake credential source; one opt-in `live`
test against a real project

**Target Platform**: the CLI today; workstream B's workers and API reuse the same code

**Project Type**: library plus CLI

**Performance Goals**: token refresh adds no more than one credential refresh per hour per profile

**Constraints**: no credentials in config, records or logs; policy checked before any model call;
offline deterministic tests

**Scale/Scope**: a handful of profiles per deployment

## Constitution Check

*GATE: passed before Phase 0 and re-checked after Phase 1.*

| Principle | How the plan complies | Status |
|---|---|---|
| I. Scientist in the loop | No change to goals, steering or labelling. | Pass |
| II. Grounded and traceable | Provenance and call records gain location and region class; non-EU processing is visible in status and export. | Pass |
| III. Safety | Screens unchanged and independent of the region policy (FR-A15); no bypass flag is added; the policy itself cannot be relaxed by flags. | Pass |
| IV. Modularity | Gateway access stays behind `ModelProvider`; agents unchanged; the token helper is a small interface faked in tests. Models remain configuration. Capabilities and fallbacks per route (research R6) keep any agent from depending on one provider's feature. | Pass |
| V. Test-first | Policy classification as pure unit tests; adapter contract tests against the stub gateway; tests listed before implementation in tasks.md. Live test opt-in. | Pass |
| VI. Observable, budgeted | Every call records location and cost or unknown; budgets apply unchanged to unknown-cost calls; usage-unreported calls are counted. | Pass |
| VII. Simplicity | No new service: Vertex is managed. One optional dependency extra. No new abstraction beyond a credential helper with a test fake. | Pass |
| Technical constraints | Secrets from the standard Google credential chain only; schema change is additive JSON (documented). | Pass |

Sensitive changes (`CLAUDE.md`), flagged in the PR: credentials handling (ADC token helper), new
external network access (Vertex hosts), a new optional dependency, and cost accounting
(`endpoint_premium`).

## Project Structure

### Documentation (this feature)

```text
specs/002-vertex-model-gateway/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/config.md
├── checklists/requirements.md
└── tasks.md
```

### Source Code

```text
src/co_scientist/
├── models/model_config.py        # platform for openai_compatible, endpoint_premium, RegionPolicy models
├── models/telemetry.py           # ModelCallRecord fields
├── models/hypothesis.py          # Provenance fields
├── config.py                     # parse [region_policy], gateway profile rules
├── providers/region_policy.py    # new: classification and enforcement (pure functions)
├── providers/vertex_auth.py      # new: ADC access-token helper (+ fake in tests)
├── providers/openai_compatible.py# Vertex base URL and bearer token
├── providers/anthropic_provider.py # drop web_fetch on Vertex
├── providers/registry.py         # record new fields; policy check inside the capability check
├── agents/*                      # provenance location (via the shared helper that builds Provenance)
├── cli.py                        # models check / status / export output
└── export.py                     # non_eu_processing section

tests/
├── unit/test_region_policy.py
├── contract/test_vertex_gateway.py
├── integration/test_gateway_run.py
└── live/test_vertex_live.py      # opt-in
examples/config/vertex-eu.toml
```

**Structure Decision**: single package, as in 001. Two small new modules under `providers/`.

## Complexity Tracking

No violations. No new service, queue or framework.
