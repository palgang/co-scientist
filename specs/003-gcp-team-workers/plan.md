# Implementation Plan: Team Deployment on GCP (EU) with Scale-to-Zero Resumable Workers

**Branch**: `003-gcp-team-workers` | **Date**: 2026-12-20 | **Spec**: [spec.md](./spec.md)

## Summary

A FastAPI service on Cloud Run (min instances 0, behind IAP) serves the team's JSON API and,
later, workstream C's UI. Each run executes in Cloud Run job executions ("segments") that own
the run's SQLite workspace (the existing v1 schema and code), snapshot it to a Cloud Storage
bucket, apply steering from an inbox of request objects, hold a lease so only one execution
writes, and start their own continuation before the job's time limit. Team settings, run
metadata, spend per run per month and an audit log are small JSON objects in the same bucket.
The team monthly cap is enforced by lowering each run's cost budget to what the team has left,
so the existing supervisor stops gracefully. Deployment and teardown are idempotent `gcloud`
scripts. Decisions and rejected alternatives are in [research.md](./research.md).

## Technical Context

**Language/Version**: Python 3.12

**Primary Dependencies**: existing package; new optional `hosted` extra: `fastapi`, `uvicorn`,
plus the `vertex` extra (google-auth) for tokens and IAP JWT verification. Cloud Storage and Cloud
Run Admin APIs over `httpx`.

**Storage**: per-run SQLite workspace (schema v1, unchanged) snapshotted to Cloud Storage; JSON
objects for hosted records ([data-model.md](./data-model.md))

**Testing**: pytest; a `BlobStore` protocol with an in-memory/local-directory implementation and a
stub HTTP server imitating the Cloud Storage JSON API subset used; an in-process `Launcher`;
FastAPI `TestClient`; `FakeModelProvider`. No test touches GCP.

**Target Platform**: Cloud Run (service and job), `europe-west4` by default

**Project Type**: library + CLI + web service

**Performance Goals**: progress no older than ~5 s; API cold start under ~5 s

**Constraints**: no always-on compute; at-rest cost < 0.10 USD/month; no secrets anywhere; offline
deterministic tests

**Scale/Scope**: ~10 members, ≤ 3 concurrent runs, runs of several hours

## Constitution Check

| Principle | How the plan complies | Status |
|---|---|---|
| I. Scientist in the loop | Every run starts from a member's goal; steering (hypotheses, reviews, marks, pause) through the API with the CLI's semantics; outputs labelled unverified as in exports. | Pass |
| II. Grounded and traceable | The workspace records and export code are reused unchanged; the API serves the same provenance, reviews and matches. | Pass |
| III. Safety | Goal screening and hypothesis screening run in the worker, inside the unchanged supervisor; the API never calls a model; no setting disables screening. | Pass |
| IV. Modularity | Cloud services behind small interfaces (`BlobStore`, `Launcher`, `Identity`) with fakes; agents and supervisor untouched. | Pass |
| V. Test-first | Contract tests for every API route and hosted record; integration test of segments, leases, steering, budget and cap with fakes. | Pass |
| VI. Observable, budgeted | Default run budget; team cap via the supervisor's own budget; progress from snapshots; resumable segments. | Pass |
| VII. Simplicity | A web service and a framework are new: justified below. No database service: the existing SQLite store is reused per run. | Pass with Complexity Tracking |
| Technical constraints | No keys: service identities only; schema unchanged; hosted JSON objects versioned (`schema: 1`). | Pass |

Sensitive changes (flagged in the PR): new external network access (Cloud Storage, Cloud Run
Admin, IAP keys), authentication and access control, persisted run state in a new location,
budget enforcement (team cap), new dependencies (`hosted` extra), deployment scripts that create
IAM bindings.

## Project Structure

```text
src/co_scientist/hosted/
├── __init__.py
├── records.py      # TeamSettings, RunMeta, Lease, SteeringRequest, MonthSpend, AuditEntry
├── store.py        # BlobStore protocol, LocalBlobStore, GcsBlobStore (httpx JSON API)
├── team.py         # settings, audit, run metadata, spend totals (on a BlobStore)
├── access.py       # roles and the access table (pure)
├── identity.py     # IAP JWT verification; development identity for file:// stores only
├── launcher.py     # Launcher protocol, CloudRunJobLauncher, InProcessLauncher
├── snapshot.py     # consistent SQLite copy, upload with generation preconditions, cached download
├── worker.py       # one segment: lease, screen/plan/execute, inbox, snapshots, cap, continuation
└── api.py          # FastAPI app per contracts/api.md
src/co_scientist/cli.py   # `co-scientist hosted serve|worker`
deploy/gcp/          # Dockerfile, deploy.sh, team.sh, teardown.sh, README.md
tests/unit/test_hosted_*.py, tests/contract/test_hosted_api.py, tests/integration/test_hosted_runs.py
```

## Complexity Tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| New web service (Cloud Run service) | Team members use a browser and the API; runs must start without a local install | The CLI alone needs every member to run the package and share a database |
| New framework (FastAPI + uvicorn) | Typed JSON API with validation from existing Pydantic records, and OpenAPI for the UI | Hand-written ASGI/WSGI handling of a dozen routes duplicates validation and error handling |
| Cloud Run job workers | Runs last hours; requests cannot | Running inside the API would be killed at the request timeout or when idle |
