# Quickstart: Validate the Vertex Gateway and Region Policy

## Offline (no GCP needed)

```bash
uv sync --locked --all-extras
uv run --locked pytest tests/unit/test_region_policy.py tests/contract/test_vertex_gateway.py \
  tests/integration/test_gateway_run.py
```

Expected: the policy tests refuse `global`, `us`, `europe-west2` and unknown regions and accept `eu`
and EU regions; the stub gateway receives Claude calls on `:rawPredict` and other calls on
`/endpoints/openapi/chat/completions`, each with a bearer token from the fake credential source; the
integration run records location and region class on every call and lists the allow-listed non-EU
route under `non_eu_processing` in its export.

## Against a real project (opt-in, spends model credit)

Prerequisites: a GCP project with Vertex AI enabled, the models enabled in Model Garden, and
`gcloud auth application-default login` (or a service account) with `roles/aiplatform.user`.

1. Copy `examples/config/vertex-eu.toml`, set `project_id`.
2. `uv run co-scientist models check --config vertex-eu.toml`: every route answers, Claude shows
   `eu`, a `global` profile (if you add one) is refused with exit code 5.
3. Only with authorization for the spend: `uv run --locked pytest --live tests/live/test_vertex_live.py`.

See [contracts/config.md](./contracts/config.md) for the configuration rules.
