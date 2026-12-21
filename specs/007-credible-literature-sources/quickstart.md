# Quickstart: Credible Literature Sources

Offline checks (no network, no model calls):

```bash
uv run --locked pytest tests/unit/test_credibility.py tests/unit/test_crossref.py \
  tests/unit/test_scholarly_api.py tests/unit/test_capabilities.py
uv run --locked pytest tests/contract/test_agents_us1.py -k "fallback or verify or evidence"
uv run --locked pytest tests/ui/test_ui_js.py
```

Expected: defaults plan `scholarly_api` with a web fallback for models with built-in web search;
an empty scholarly search adds web search to the step and logs the note; sources carry types,
retraction flags and DOI checks; full and deep reviews record evidence strength; older records
load unchanged.

Manual check (uses the network and a model provider; only with authorization for the spend):

```bash
uv run co-scientist models list            # literature column: client_tools: scholarly_api + web fallback
uv run co-scientist goal new "..."
uv run co-scientist run plan <goal-id> --budget-cost 1 --max-iterations 1
uv run co-scientist run start <run-id> --follow
uv run co-scientist hypotheses show <hypothesis-id>   # sources show type and DOI check; reviews show evidence
```
