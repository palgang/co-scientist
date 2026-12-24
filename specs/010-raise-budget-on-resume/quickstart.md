# Quickstart: validating a raise

Offline checks:

```bash
uv run --locked pytest tests/unit/test_budget_raise.py tests/contract/test_hosted_resume_api.py \
  tests/contract/test_cli_budget_raise.py tests/integration/test_budget_raise.py tests/ui
```

By hand with a real model (this spends money):

1. `co-scientist run plan <goal> --budget-cost 0.50 --max-iterations 5`, then `run start <run>`: it
   stops with "budget".
2. `co-scientist run start <run>`: exit code 3, asking for a higher limit.
3. `co-scientist run start <run> --budget-cost 0.40`: exit code 3, naming the limit.
4. `co-scientist run start <run> --budget-cost 1.00`: it continues. `status <run>` shows the raise
   and the cost against 1.00.

Expected behaviour is in [contracts/](./contracts/).
