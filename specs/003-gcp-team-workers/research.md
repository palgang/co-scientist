# Research and Architecture Decision Record: Team Deployment on GCP

Decisions for [plan.md](./plan.md). Prices are list prices as remembered from vendor pricing
pages and **must be re-checked** before deployment (Google's documentation host was not reachable
from the planning environment); every one of them is small next to the 20 USD/month ceiling, so a
moderate error does not change any decision. "Idle" means no run active and nobody using the UI.

Requester guidance (2026-12-20): EU is a preference, not a hard constraint; make pragmatic
decisions, make it work first, tighten later.

## Summary of the architecture

```text
 browser ──IAP──▶ Cloud Run service "co-scientist-api" (min instances 0)
                   │  FastAPI: JSON API + static UI (workstream C)
                   │  reads run snapshots, writes run metadata and steering requests
                   ▼
            Cloud Storage bucket (EU)  ◀──────────── Cloud Run job "co-scientist-worker"
              runs/<id>/meta.json                    one execution per run segment
              runs/<id>/workspace.db  (snapshot)     owns the run's SQLite workspace,
              runs/<id>/inbox/*.json  (steering)     uploads snapshots, applies steering,
              runs/<id>/lease.json                   continues itself before its time limit
              team/settings.json, team/audit/*
                   │
                   ▼
            Vertex AI (workstream A) — the only model gateway
```

## R1. Compute for the API

| Option | Idle cost | Load cost | EU | Verdict |
|---|---|---|---|---|
| **Cloud Run service, min instances 0** | 0 | per vCPU-second while serving; well inside the free tier for a 10-person team | all EU regions | **Chosen** |
| Cloud Functions | 0 | similar | yes | Same runtime underneath; a long-lived FastAPI app fits a service better |
| App Engine standard | 0 when scaled down | similar | some EU regions | Older platform; IAP works but adds an app-wide singleton |
| GKE Autopilot / Compute Engine | cluster fee or VM always on | — | yes | Rejected: always-on compute |

## R2. Compute for multi-hour runs

| Option | Idle cost | Fits multi-hour runs | Verdict |
|---|---|---|---|
| **Cloud Run job, one execution per run segment** | 0 | yes: task timeout configurable up to 168 h, retries on failure | **Chosen** |
| Run inside the API request | 0 | no: request timeout (max 60 min) and the instance may be stopped when idle | Rejected |
| Cloud Run worker pool | billed while an instance exists | yes | Rejected: scaling to zero needs our own autoscaler |
| Batch / Compute Engine VM per run | 0 between runs | yes | Rejected: slower start, more IAM and networking setup |

Segments: a worker execution runs until a soft deadline (default 4 h, below the job's task
timeout), asks the supervisor to pause (existing `RunControl` pause), uploads the snapshot and
starts the next execution for the same run, after releasing the run's lease. A segment that fails
with an error records the failure and launches its own retry the same way; the job itself runs
with no Cloud Run retries, so a failure is never retried twice. The retry resumes from the last
snapshot: the existing supervisor already re-queues tasks that were running (Principle VI), so
completed tasks are never repeated. A run
whose segments fail `max_consecutive_failures` times in a row (default 3) is marked failed.

## R3. Run state (the main open question of the epic)

| Option | Idle cost | Concurrency | Schema change | Verdict |
|---|---|---|---|---|
| SQLite on a Cloud Storage FUSE mount | storage only | unsafe: no POSIX locking, partial writes | none | Rejected: corruption risk |
| Firestore | 0 within free tier | good | full rewrite of the store | Rejected for now: largest diff, no benefit at this scale |
| Cloud SQL (Postgres) | ~8–10 USD/month for the smallest instance, always on | good | new store implementation | Rejected: always-on, half the ceiling |
| **SQLite per run, owned by one worker, snapshotted to Cloud Storage** | cents | one writer per run (lease); readers use snapshots | none: the existing store and schema | **Chosen** |

Each run gets its own SQLite workspace with the existing schema (v1) and the existing
`SQLiteMemory`, so the supervisor, steering, status and export code are reused unchanged. The
worker that holds the run's lease is its only writer. It uploads a consistent copy (SQLite backup
API) to `runs/<id>/workspace.db` at most every 5 s while running and at the end of each segment,
with a generation precondition so a stale worker can never overwrite a newer snapshot. The API
reads the latest snapshot (cached by generation) to serve progress and detail, so progress is at
most a few seconds old (FR-B15).

Steering from the API cannot write into the worker's database, so it is written as an **inbox**
object (`runs/<id>/inbox/<ulid>.json`). The worker polls its inbox every 2 s and calls the
existing steering functions on its own database (which in turn defer to the running supervisor
through `RunControl`), then deletes the object. A run that is between executions applies its
inbox when the next execution starts. A draft or finished run with no worker gets a short worker
execution that applies the inbox and exits.

Migration: none. The CLI's workspace format is the per-run format; `co-scientist hosted import`
can upload an existing local run (out of scope for v1, noted as follow-up).

## R4. Leases (one writer per run)

`runs/<id>/lease.json` holds the execution name and an expiry 60 s ahead, renewed every 20 s,
written with `ifGenerationMatch`. A worker that cannot take or renew the lease stops writing and
exits without uploading. Cloud Storage's conditional writes are strongly consistent, so this is a
correct mutual-exclusion primitive at this scale.

## R5. Team spend and the monthly cap

Each worker writes `runs/<id>/spend/<YYYY-MM>.json` (cost, unpriced calls, tokens), updated with
each snapshot. The month's team total is the sum over those objects (a list call over a few
dozen small objects). Enforcement reuses the supervisor's own budget:

- at the start of every segment, the run's effective cost limit becomes
  `min(run budget, run's spend so far + (team cap − team spend this month))`, so the supervisor
  stops gracefully and still writes its meta-review and overview (FR-014);
- every 30 s the worker re-reads the team total and requests a pause if the cap is reached, which
  bounds overshoot by concurrent runs to the tasks in flight (SC-B04);
- `POST /runs` is refused when the month's total has reached the cap.

Default run budget (configurable): 5 USD cost, 8 h wall clock, 3 iterations. Calls with unknown
price count toward tokens and time only and are reported separately (FR-026).

## R6. Authentication and access

| Option | Idle cost | Verdict |
|---|---|---|
| **IAP enabled directly on the Cloud Run service** | 0, no load balancer | **Chosen** |
| IAP behind an external HTTPS load balancer | ~18 USD/month forwarding rule | Rejected: most of the ceiling |
| Firebase Auth / Identity Platform in the app | 0 at this scale | Rejected: own login flow to build and secure |
| Cloud Run IAM invoker only | 0 | Rejected: browsers cannot present identity tokens |

The team list is the IAP access policy (`roles/iap.httpsResourceAccessor` per member), managed
with `deploy/gcp/team.sh add|remove EMAIL`. The API additionally verifies IAP's signed header
(`x-goog-iap-jwt-assertion`) against Google's IAP keys and the configured audience, and refuses
requests without it, so a misconfigured ingress cannot open the app. The exact audience string for
IAP on Cloud Run is **to verify** during the first deployment (it is a setting, not code).
Administrators are listed in team settings (`team/settings.json`), seeded from the deployer's
account.

Access rules (FR-B12):

| Action | Member, own run | Member, other's run | Administrator |
|---|---|---|---|
| List and view runs, progress, hypotheses, tournament, export | yes | yes | yes |
| Create a run | yes | — | yes |
| Steer, pause, resume, stop, delete | yes | no | yes |
| Change team settings (default budget, cap, admins) | no | no | yes |

## R7. API framework

**Decision**: FastAPI with uvicorn, in a new optional `hosted` extra. It gives typed request and
response models from the existing Pydantic records and OpenAPI for workstream C. Alternatives:
Starlette alone (less typing help), Flask (sync, no Pydantic models). This is a new service and a
new framework, so it has a Complexity Tracking entry.

Cloud APIs (Storage JSON API, Cloud Run Admin API v2) are called with the existing `httpx` and the
workstream A token helper, rather than adding the Google client libraries.

## R8. Deployment and teardown

**Decision**: idempotent `gcloud` scripts in `deploy/gcp/` (`deploy.sh`, `team.sh`,
`teardown.sh`) and a `Dockerfile`. Terraform was considered: it gives drift detection and
`destroy`, but adds a tool, a state bucket and a second language for a dozen resources. The
scripts name every resource they create; `teardown.sh` deletes exactly those, and keeps the data
bucket unless `--delete-data` is given.

Service identities: `co-scientist-api` (read and write the bucket, run the worker job,
`aiplatform.user` not needed) and `co-scientist-worker` (bucket read and write,
`aiplatform.user`, run its own job for continuation). No keys and no Secret Manager entries:
nothing in this design is a secret.

## R9. At-rest cost estimate (FR-B07)

| Item | Estimate (USD/month) |
|---|---|
| Cloud Run service and job, idle | 0.00 |
| Artifact Registry, one ~0.4 GB image (0.5 GB free) | 0.00–0.05 |
| Cloud Storage, < 1 GB of run data (Standard, EU region) | 0.02 |
| Cloud Logging, within the 50 GiB free allotment | 0.00 |
| IAP on Cloud Run | 0.00 |
| Secret Manager | not used |
| **Total at rest** | **< 0.10**, against a 20 USD ceiling |

Under load, a 4-hour run at 1 vCPU / 1 GiB costs roughly 0.35 USD of Cloud Run compute; model
tokens dominate and are capped by R5.

## R10. Region

Default region `europe-west4` (Netherlands): Cloud Run, jobs, Artifact Registry and Cloud Storage
are all available there, and Gemini models are served there. Claude uses the `eu` multi-region
(workstream A). Region is one deployment setting.
