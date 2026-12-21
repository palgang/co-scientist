# Implementation Plan: Research Overview on the Run Page

**Branch**: `claude/project-thread-27ial2` | **Date**: 2026-12-21 | **Spec**: [spec.md](./spec.md)

## Summary

The team API gains one read-only endpoint, `GET /api/runs/{id}/overview`, returning the run's
latest research overview and latest per-iteration feedback. It selects them from the meta-reviews
the export already filters (FR-021): the filtering moves into one function in `export.py` that
both the export and the endpoint call, so the page can never show what the export holds back. The
run view fetches the endpoint with the hypothesis list on every load and poll, and renders a
"Research overview" section: the overview, or why there is none, then the latest feedback.
Decisions are in [research.md](./research.md); the endpoint and view changes are in
[contracts/](./contracts/).

## Technical Context

**Language/Version**: Python 3.12 (API); JavaScript ES2022 modules (UI, no build step)

**Primary Dependencies**: none new (FastAPI in the `hosted` extra; plain JS modules)

**Storage**: none new; reads existing `MetaReview` records from the run's workspace snapshot

**Testing**: pytest (export unit tests, hosted API contract tests); `node --test` for rendering,
driven from pytest (`tests/ui/test_ui_js.py`)

**Target Platform**: Cloud Run API service; current desktop browsers

**Project Type**: single Python package with a static web UI

**Performance Goals**: no slower page refresh: the endpoint reads only meta-reviews, hypotheses
and reviews, within the existing 3 s polling

**Constraints**: offline, deterministic tests; no schema change; no model call from the API

**Scale/Scope**: one endpoint, one view section, one shared filter function

## Constitution Check

| Principle | How the plan complies | Status |
|---|---|---|
| I. Scientist in the loop | Shows the scientist the run's synthesis and latest feedback without a download; no change to steering. | Pass |
| II. Grounded and traceable | Each direction's hypotheses link to their pages (provenance, reviews) and carry the unverified label. | Pass |
| III. Safety | The endpoint uses the export's withholding filter (one shared function), so withheld hypotheses and meta-reviews written before a withholding are never served. No bypass. | Pass |
| IV. Modularity | The UI uses only the team API; the API reads records through the memory interface; no agent changes. | Pass |
| V. Test-first | Export filter, API contract and rendering tests are written and seen failing first. | Pass |
| VI. Observable, budgeted | No model call, no new compute, no cost accounting change. | Pass |
| VII. Simplicity | One endpoint and one function reused; no new dependency, service or framework. | Pass |
| Technical constraints | No schema change, no secrets, no new network access. | Pass |

Sensitive changes: none of the listed kinds is changed. The feature serves meta-review prose on a
new route, which relies on the export's withholding filter (Principle III); the PR calls this out.

Post-design re-check: unchanged, Pass.

## Project Structure

### Documentation (this feature)

```text
specs/006-run-overview/
├── spec.md, plan.md, research.md, data-model.md, quickstart.md, tasks.md
├── checklists/requirements.md
└── contracts/api.md, contracts/ui.md
```

### Source Code (repository root)

```text
src/co_scientist/export.py              # visible_meta_reviews(): the shared withholding filter
src/co_scientist/hosted/api.py          # GET /api/runs/{id}/overview
src/co_scientist/hosted/ui/api.js       # overview(id)
src/co_scientist/hosted/ui/render.js    # overviewSection() in runView
src/co_scientist/hosted/ui/app.js       # fetch the overview with the hypothesis list
src/co_scientist/hosted/ui/styles.css   # wrap overview text

tests/unit/test_lifecycle_and_export.py # shared filter
tests/contract/test_hosted_api.py       # endpoint
tests/ui/js/render.test.mjs, api.test.mjs, fixtures.mjs
```

**Structure Decision**: extend the existing hosted API and web UI; no new modules.

## Complexity Tracking

None.
