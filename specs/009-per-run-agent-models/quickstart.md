# Quickstart: validating per-run model selection

Offline checks:

```bash
uv run --locked pytest tests/unit/test_model_choice.py tests/contract/test_hosted_models_api.py \
  tests/contract/test_cli_models.py tests/integration/test_hosted_run_models.py tests/ui
```

By hand, without calling a model (start the API only; do not let a worker run with real credentials):

```bash
export CO_SCIENTIST_HOSTED_STORE=file:///tmp/cs-store CO_SCIENTIST_DEV_USER=me@lab.eu \
  CO_SCIENTIST_ADMINS=me@lab.eu
uv run co-scientist --config my-gemini-config.toml hosted serve
```

1. Open `#/admin/models`, allow two models, save. `team/audit/` holds the change.
2. Open `#/new`: seven selectors list those two models and the default.
3. Start a run with one model changed. `runs/hr_…/meta.json` has `models.chosen` and `defaults`.
4. `curl -X POST …/api/runs` with `{"goal": "g", "models": {"safety": "x"}}`: 422 naming safety.
5. `co-scientist --config my-gemini-config.toml run plan <goal> --model safety=x`: exit code 1 with the same message.

Expected behaviour is in [contracts/](./contracts/).
