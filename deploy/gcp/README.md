# Deploying Co-Scientist for a team on GCP

One GCP project hosts the team API (a Cloud Run service behind Identity-Aware Proxy) and the run
workers (a Cloud Run job, one execution per run segment). Nothing runs when nobody is working:
the service scales to zero and a job execution exists only while a run is being worked on.
Design and decisions: [specs/003-gcp-team-workers](../../specs/003-gcp-team-workers/).

## Prerequisites

- `gcloud` signed in as someone who can create the resources below in the project (Owner, or
  Editor plus Project IAM Admin and IAP Policy Admin).
- Vertex AI access to the models in your configuration: Claude models must be enabled in the
  Model Garden and need quota in the chosen location (a new project starts at zero; request an
  increase on the Quotas page). See [docs/models.md](../../docs/models.md).
- An OAuth consent screen for the project (IAP uses it to sign members in). For an organization
  account choose "Internal".

## Deploy

```bash
PROJECT=my-project REGION=europe-west4 deploy/gcp/deploy.sh \
  --admin you@example.com --config examples/config/vertex-eu.toml
PROJECT=my-project deploy/gcp/team.sh add colleague@example.com
```

`deploy.sh` is idempotent: run it again to roll out a new version or change administrators. The
`--config` file (model profiles, with `project_id` set to your project) is stored in the bucket as
`team/co-scientist.toml`; without it the built-in defaults apply. Team settings (default budget,
monthly cap, concurrent runs, administrators) are changed by an administrator in the app.

## What it creates

All names are in [`env.sh`](env.sh).

| Resource | Name | Purpose |
|---|---|---|
| Artifact Registry repository | `co-scientist` | the container image |
| Cloud Storage bucket | `PROJECT-co-scientist` | runs (metadata, workspace snapshots, steering, spend), team settings, audit log |
| Cloud Run service | `co-scientist-api` | the team API; min 0 instances; IAP; not public |
| Cloud Run job | `co-scientist-worker` | run segments (5 h task timeout; segments end after 4 h and continue) |
| Service account | `co-scientist-api` | bucket objects; starts worker executions |
| Service account | `co-scientist-worker` | bucket objects; `roles/aiplatform.user`; continues its own runs |
| IAM bindings | | IAP service agent may invoke the service; members have `roles/iap.httpsResourceAccessor` |

No keys or secrets are created: both identities use their service accounts. Cloud Build also keeps
its source uploads in its own `PROJECT_cloudbuild` bucket, which it manages.

## Cost at rest

| Item | USD/month |
|---|---|
| Cloud Run service and job, idle | 0.00 |
| Artifact Registry, one image (~0.4 GB; 0.5 GB free) | 0.00–0.05 |
| Cloud Storage, < 1 GB of run data | ~0.02 |
| IAP on Cloud Run, Cloud Logging within the free allotment | 0.00 |
| **Total** | **< 0.10** |

A 4-hour run uses about 0.35 USD of Cloud Run compute; model calls dominate and are bounded by
each run's budget and the team's monthly cap.

## Tear down

```bash
PROJECT=my-project deploy/gcp/teardown.sh                 # keeps the bucket (run data)
PROJECT=my-project deploy/gcp/teardown.sh --delete-data   # removes the bucket too
```

The APIs stay enabled; disabling them is a separate, project-wide decision.
