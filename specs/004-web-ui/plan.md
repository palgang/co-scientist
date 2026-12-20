# Implementation Plan: Web UI for Submitting, Steering and Inspecting Runs

**Branch**: `004-web-ui` | **Date**: 2026-12-20 | **Spec**: [spec.md](./spec.md)

## Summary

A small single-page UI, in plain HTML, CSS and JavaScript modules with no build step, is shipped in
the Python package and served by workstream B's API service at `/`, behind the same IAP sign-in and
identity check. It uses only B's API: the run list, a submit form, a run view with live progress
(polling), steering controls offered only to the run's owner or an administrator, hypothesis detail
with reviews, matches, rating history, cluster, lineage and provenance, a tournament view, and
exports. Decisions are in [research.md](./research.md); the views and the API calls each one makes
are in [contracts/ui.md](./contracts/ui.md).

## Technical Context

**Language/Version**: JavaScript (ES2022 modules, current desktop browsers); Python 3.12 for serving

**Primary Dependencies**: none new. FastAPI's `StaticFiles` (already in the `hosted` extra).

**Storage**: none; the UI owns no data

**Testing**: `node --test` for rendering and client logic (driven from pytest); FastAPI
`TestClient` for serving; a manual Playwright walkthrough against the API with fake data

**Target Platform**: desktop browsers; served from the Cloud Run API service

**Performance Goals**: progress within 5 s of the API (3 s polling)

**Constraints**: no always-on compute; no new dependency or toolchain; offline tests

**Scale/Scope**: ~10 members; runs with up to hundreds of hypotheses (lists paginated)

## Constitution Check

| Principle | How the plan complies | Status |
|---|---|---|
| I. Scientist in the loop | The owner steers (hypotheses, reviews, marks, pause, resume) from the run view with the CLI's semantics. | Pass |
| II. Grounded and traceable | Every hypothesis shows the unverified label and a path to its provenance, sources, reviews and matches; non-EU processing is shown. | Pass |
| III. Safety | The UI shows refusals and withheld counts and offers no override; screening stays in the worker. | Pass |
| IV. Modularity | The UI talks only to B's API; rendering is separate from the API client. | Pass |
| V. Test-first | Tests for each view's rendering and client rules before the code; serving tests. | Pass |
| VI. Observable, budgeted | Budget, spend and the team cap are shown; no new compute. | Pass |
| VII. Simplicity | No framework, bundler or npm dependencies. | Pass |
| Technical constraints | No schema change, no secrets. | Pass |

Sensitive changes: none of the listed kinds. The UI is a new user-facing surface served by the
existing authenticated service.

## Project Structure

```text
specs/004-web-ui/
├── spec.md, plan.md, research.md, quickstart.md, tasks.md
└── contracts/ui.md

src/co_scientist/hosted/ui/
├── index.html          # shell, navigation, aria-live status region
├── styles.css
├── api.js              # fetch wrapper: errors, session expiry, cold start
├── render.js           # pure functions: records -> DOM
├── app.js              # routing (URL hash), views, polling
src/co_scientist/hosted/api.py   # serves ui/ at / (StaticFiles)

tests/ui/
├── js/*.test.mjs       # node --test: rendering and client rules
├── test_ui_js.py       # runs node --test from pytest
├── test_ui_served.py   # served behind identity; files present in the package
└── walkthrough.mjs     # manual Playwright walkthrough (not in CI)
```

## Complexity Tracking

None.
