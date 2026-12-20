# Quickstart: Validate the Team Deployment

## Offline

```bash
uv sync --locked --all-extras
uv run --locked pytest tests/unit/test_hosted_*.py tests/contract/test_hosted_api.py \
  tests/integration/test_hosted_runs.py
```

Expected: every API route refuses requests without a verified identity; the access table holds
for member, owner and admin; a run created through the API is executed by an in-process worker
against `FakeModelProvider`, survives a forced stop between segments without repeating completed
tasks, applies steering sent while it runs, and stops gracefully at its budget and at the team cap.

## Locally, end to end (no GCP)

```bash
CO_SCIENTIST_HOSTED_STORE=file:///tmp/cs-bucket CO_SCIENTIST_DEV_USER=you@example.com \
  uv run co-scientist hosted serve --config examples/config/mixed.toml
```

Development identity is accepted only with a `file://` store, never with Cloud Storage.

## On GCP

Follow `deploy/gcp/README.md`: `deploy.sh` into an empty project, `team.sh add` for each member,
open the service URL, start a short run; `teardown.sh` removes everything it created.
