# Quickstart: Research Overview on the Run Page

1. Run the tests:

   ```bash
   uv run --locked pytest tests/unit/test_lifecycle_and_export.py tests/contract/test_hosted_api.py tests/ui
   ```

2. See it in a browser: start the local API with fake data as in
   [specs/004-web-ui/quickstart.md](../004-web-ui/quickstart.md), finish a run, and open its run
   page. The "Research overview" section shows the overview with its directions; a running run
   shows "will be written when the run finishes" and its latest feedback.
