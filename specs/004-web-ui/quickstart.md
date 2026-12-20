# Quickstart: Validate the Web UI

## Offline

```bash
uv run --locked pytest tests/ui
```

Runs the rendering and client tests (`node --test tests/ui/js`, needs Node 20+) and the serving tests.

## In a browser, locally

```bash
CO_SCIENTIST_HOSTED_STORE=file:///tmp/cs-bucket CO_SCIENTIST_DEV_USER=you@example.com \
CO_SCIENTIST_ADMINS=you@example.com uv run --locked co-scientist --config co-scientist.toml hosted serve
```

Open http://127.0.0.1:8080/, start a run, watch it, open a hypothesis and the tournament, export.
`node tests/ui/walkthrough.mjs URL` drives the same steps with Playwright and saves screenshots.

## Deployed

Open the service URL; IAP signs you in and the UI loads at `/`.
