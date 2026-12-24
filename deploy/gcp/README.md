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
- Sign-in for members. IAP's Google-managed sign-in admits only accounts in the project's own
  Google Cloud organization. For anyone else (Gmail accounts, other domains, or a project without
  an organization), create a custom OAuth client before adding members:
  1. Google Auth Platform → Branding: app name and support email.
  2. Audience: External. In Testing status, add each member as a test user (no Google
     verification needed); publishing the app instead requires verification.
  3. Clients → Create client → Web application; then add the redirect URI
     `https://iap.googleapis.com/v1/oauth/clientIds/CLIENT_ID:handleRedirect`.
  4. Security → Identity-Aware Proxy → Applications → `co-scientist-api` settings → custom OAuth
     client: enter the client ID and secret. The secret stays in IAP; the scripts never see it.

## Deploy

```bash
PROJECT=my-project REGION=europe-west4 deploy/gcp/deploy.sh \
  --admin you@example.com --config examples/config/vertex-eu.toml
PROJECT=my-project deploy/gcp/team.sh add colleague@example.com
```

Members open the service URL; IAP signs them in and the web UI loads at `/`, served by the same
service as the API (no extra resources). `deploy.sh` is idempotent: run it again to roll out a new version or change administrators. The
`--config` file (model profiles, with `project_id` set to your project) is stored in the bucket as
`team/co-scientist.toml`; without it the built-in defaults apply. Team settings (default budget,
monthly cap, concurrent runs, administrators) are changed by an administrator through the API
(`PUT /api/settings`), and the Gemini models members may choose on the "Allowed models" screen. Those
not in the `--config` file are called in the same project.

## Releases

Once deployed, new versions are rolled out as releases from GitHub Actions, not by hand. Run
[`github.sh`](github.sh) once to allow it; the setup, cutting a release and rolling back are in
[docs/development.md](../../docs/development.md#releases). `deploy.sh` stays the way to change
settings and the deployment itself.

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
| Service account | `co-scientist-build` | builds the image: reads Cloud Build source uploads, pushes to the repository, writes build logs |
| Service account | `co-scientist-deployer` | `github.sh` only: pushes release images, updates the service and the job |
| Workload identity pool | `co-scientist-github` | `github.sh` only: lets the repository's deploy job act as the deployer, without a key |
| IAM bindings | | IAP service agent may invoke the service; members have `roles/iap.httpsResourceAccessor` |

No keys or secrets are created: every identity is a service account. Image sources are uploaded
to Cloud Build's `PROJECT_cloudbuild` bucket (created if missing); teardown removes the uploads
but leaves that bucket, which Cloud Build shares with anything else built in the project.

If your Google Cloud organization restricts IAM members to its own domain (the
`iam.allowedPolicyMemberDomains` policy, on by default for new organizations), `team.sh add` fails
with "do not belong to a permitted customer" for accounts outside it, such as Gmail addresses. An
organization policy administrator can allow them for this project only:

```bash
gcloud services enable orgpolicy.googleapis.com --project my-project
cat > /tmp/allow-members.yaml <<'EOF'
name: projects/my-project/policies/iam.allowedPolicyMemberDomains
spec:
  rules:
  - allowAll: true
EOF
gcloud org-policies set-policy /tmp/allow-members.yaml
```

## Cost at rest

| Item | USD/month |
|---|---|
| Cloud Run service and job, idle | 0.00 |
| Artifact Registry, one image (~0.4 GB; 0.5 GB free); each further release kept adds up to 0.04 | 0.00–0.05 |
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
