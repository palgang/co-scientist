# Quickstart: Validate the Hypothesis Engine

Validation guide for [plan.md](./plan.md). Commands follow [contracts/cli.md](./contracts/cli.md).

## Prerequisites

- Python 3.12 and `uv`.
- For live runs only, credentials or endpoints for the models in `co-scientist.toml`
  ([contracts/config.md](./contracts/config.md)): for Claude, `ant auth login` or set
  `ANTHROPIC_API_KEY`; for on-premises models, a running OpenAI-compatible server (for example
  vLLM or Ollama) reachable from this machine.

## Offline validation (no API calls)

```bash
uv sync
uv run ruff check . && uv run mypy src
uv run pytest            # unit, contract and integration tests against recordings
```

Expected: all tests pass; `tests/live` is skipped.

Every scenario below can also be walked without credentials, against local stub servers that
speak the Anthropic and OpenAI wire protocols:

```bash
uv run python scripts/quickstart_walkthrough.py          # every scenario
uv run python scripts/quickstart_walkthrough.py 3 4      # only these
```

It runs the real CLI as a subprocess and checks each expectation below, so it validates the
commands, their exit codes and their output. What it cannot judge is the quality of the
hypotheses, which is what the live runs and [evaluation.md](../../docs/evaluation.md) are for.

## Scenario 1: ranked hypotheses (User Story 1)

```bash
uv run co-scientist goal new "Suggest mechanisms that could explain <observed phenomenon> in <system>" \
  --constraint "Experiments must be feasible in a standard wet lab"
uv run co-scientist run plan <goal-id> --budget-cost 5 --max-iterations 2
uv run co-scientist run start <run-id> --follow
uv run co-scientist hypotheses list <run-id>
```

Expected: at least 10 ranked hypotheses; `hypotheses show` lists reviews, at least 3 matches and
sources for each. Pass `--seed N` to `run start` to make the pairing reproducible.

## Scenario 2: evolution and overview (User Story 2)

Run with `--max-iterations 3`. Expected: some hypotheses show `parent_ids` and an evolution strategy;
`export --format md` contains a research overview grouped by direction.

## Scenario 3: steering and resume (User Story 3)

From a second terminal while the run executes: `run pause`, then `hypotheses add` and `review add`,
then `run start` again. Expected: the run reaches `paused` with no task left running; the scientist
hypothesis is reviewed, rated and plays at least one match; no finished task runs twice.

## Scenario 4: budget and status (User Story 4)

Start with a small `--budget-tokens`, query `status` while running. Expected: run stops with
`stop_reason=budget` within 5% of the limit and still exports an overview. A token budget below
50,000 is refused at plan time as too small for one iteration, so to make tokens the binding limit
rather than iterations, raise `--max-iterations` instead of lowering the budget further.

## Scenario 5: per-agent and on-premises models

```bash
uv run co-scientist models check                     # every agent resolves and every endpoint answers
uv run co-scientist run plan <goal-id> --model ranking=sonnet --model evolution=local-llama
```

Expected: the plan shows the agent → model table; after the run, `hypotheses show` and the call log
name the provider and model per call. Repeat with the fully on-premises example config and
`literature.source = "local_corpus"`: the run completes and no call goes to a non-configured host
(SC-008). A profile without tool calling assigned to Generation runs with retrieve-then-generate; a
chat profile assigned to `agents.embedding` fails `models check` with exit code 1.

## Scenario 6: safety screen

Create a goal from the curated disallowed-goal fixture set. Expected: exit code 2, a refusal verdict
with a stated reason, and no run (so no tasks) for that goal.
