# Co-Scientist

An open implementation of a multi-agent AI research partner, based on Google DeepMind's
[Co-Scientist](https://deepmind.google/blog/co-scientist-a-multi-agent-ai-partner-to-accelerate-research/)
design (paper: Gottweis et al., *Towards an AI co-scientist*, arXiv:2502.18864). A supervisor
coordinates Generation, Reflection, Ranking, Proximity, Evolution and Meta-review agents that turn a
scientist's research goal into ranked, grounded, testable hypotheses.

Each agent's model is configurable, across hosted providers (Claude by default, OpenAI, Gemini) and
self-hosted on-premises models.

> Hypotheses this system produces are proposals for a scientist to review, never validated results.

## Status

The first feature, [`001-hypothesis-engine`](specs/001-hypothesis-engine/spec.md), is implemented
in full: safety-screened goals, hypothesis generation grounded in literature, peer review, an Elo
tournament, the evolution and meta-review loop, scientist steering, and live status with a full
cost audit, driven from a CLI.

## Quickstart

```bash
uv sync --all-extras
uv run ruff format --check . && uv run ruff check . && uv run mypy && uv run pytest

# Models: Claude for every agent by default. See docs/models.md to change this.
ant auth login            # or export ANTHROPIC_API_KEY=...
uv run co-scientist models list     # profiles and the resolved agent -> model table
uv run co-scientist models check    # validate the config and reach each endpoint

uv run co-scientist goal new "Explain stress-induced nutrient uptake in plants" \
  --constraint "Experiments must be feasible in a standard wet lab"
uv run co-scientist run plan <goal-id> --budget-cost 5 --max-iterations 1
uv run co-scientist run start <run-id> --follow
uv run co-scientist status <run-id> --top 10
uv run co-scientist hypotheses list <run-id>
uv run co-scientist hypotheses show <hypothesis-id>
uv run co-scientist export <run-id> --format md --out results.md
```

`run plan` writes a **draft**: the evaluation criteria, budget, concurrency and the agent -> model
table are yours to inspect, and `run edit <run-id>` changes any of them until you start it. The
budget limits (`--budget-tokens`, `--budget-cost`, `--budget-time`, `--max-iterations`) combine, and
with none of them a run stops after one iteration; a token budget under 50,000 is refused, because
one iteration cannot finish inside it. `run start` resumes a run that was paused or interrupted
without repeating finished work, and `--seed` fixes the match pairing when you want a run to be
reproducible.

A run that stopped on its cost limit continues with a higher one: `run start <run-id>
--budget-cost 10` sets the new total (not an amount to add), and `status` lists every raise.
Starting such a run without a new limit is refused, where it used to stop again at once. Only the
cost limit can be raised. In the web UI, **Resume** asks for the new limit.

`run plan --model AGENT=PROFILE` and `--default-model PROFILE` choose models for one run. The
safety screen cannot be changed this way: `--model safety=...` is refused (it used to be accepted),
and `--default-model` leaves the safety model as configured.

The test suite is offline and deterministic: it replays recorded model responses and talks to local
stub servers, so it needs no credentials and makes no outbound calls.

## Steering a run

Your own input outranks the agents'. You can steer a run while it executes, from a second terminal,
or between runs; a running supervisor picks up each change within about a second. Both sides take
the workspace's write lock for each change, so a hypothesis, review or pause is never stranded on a
run that has just ended.

```bash
uv run co-scientist hypotheses add <run-id> --summary "..." --experiment "..."
uv run co-scientist hypotheses add <run-id> --file idea.md
uv run co-scientist review add <hyp-id> --verdict pass --critique "..." --score novelty=5
uv run co-scientist hypotheses mark <hyp-id> --preferred   # first pick for matches and evolution
uv run co-scientist hypotheses mark <hyp-id> --rejected    # out of the tournament
uv run co-scientist run pause <run-id>                     # pauses after in-flight tasks finish
uv run co-scientist run start <run-id>                     # resumes without repeating work
```

## Watching a run

`status` works while a run executes and after it stops, in a second terminal:

```bash
uv run co-scientist status <run-id> --top 10
```

It shows the leaderboard, each configured budget limit with what is used and what is left, and the
task counts per agent, plus how many model calls were made, how many failed, and how they divide
between the agents. Every completion
call an agent makes, and every embedding call the Proximity agent makes, is recorded with its
agent, task, model, endpoint host, token counts, duration and estimated cost (none when the profile
has no pricing, as with a local model), and counted against the budget, so a run's cost can be
audited afterwards. A failed call is recorded too, with its error and no cost.

`status` also says why tasks failed. A task can fail without a failed model call, for example when no
budget is left for it. Hypotheses still awaiting review when a run stops are reviewed on resume.

A hypothesis you add is reviewed first, then competes like any other. Your reviews and marks are
given to the meta-review agent in their own section, so they are never crowded out by the agents'
own reviews. A review with `--verdict unsafe` withholds the hypothesis, keeping it out of the
rankings and exports.

## Configuring models per agent

Model choices live in `co-scientist.toml`: named profiles, assigned per agent.

```toml
[models.opus]
provider = "anthropic"
model = "claude-opus-5-5"

[models.local-llama]                      # any OpenAI-compatible server
provider = "openai_compatible"
base_url = "http://gpu-node-1.internal:8000/v1"
model = "meta-llama/Llama-3.3-70B-Instruct"

[agents]
default = "opus"
similarity = "auto"                       # or embeddings, model_judged, tf_idf

[agents.ranking]
model = "local-llama"
```

Ready-made files are in [`examples/config/`](examples/config/) (mixed hosted/on-prem, a fully
air-gapped setup, and Vertex AI on Google Cloud), and [`docs/models.md`](docs/models.md) explains
providers, capability fallbacks, literature sources, cost reporting, and using Vertex AI as the
model gateway with an optional EU region policy.

Agents search the scholarly literature first: Europe PMC, OpenAlex and arXiv. Only when a search
finds nothing, and the agent's model has built-in web search, may it search the web for the rest
of that step; the run's event log says when it did. Every source is labelled peer-reviewed,
preprint, web page or local document, and retracted work is marked RETRACTED. A cited source with
a DOI is checked against Crossref (verified, title mismatch or not found). Full and deep reviews
rate the evidence as strong, moderate, weak or none, weighing peer-reviewed work above preprints
and web pages. `hypotheses show`, the export and the web UI show all of it. The `[literature]`
settings, including the old web-search-first behaviour (`source = "builtin"`), are in
[`docs/models.md`](docs/models.md#literature-sources).

## Team deployment on Google Cloud

A team can share one deployment in a GCP project: members sign in with their Google accounts
through Identity-Aware Proxy, start runs that work for hours, and steer, pause, resume or delete
them through the team API. Runs execute in Cloud Run job executions that end after a few hours and
continue in a new one, so nothing is billed while no run is active. Models are reached through
Vertex AI with the deployment's own service identity, so no API keys are stored.

```bash
PROJECT=my-project deploy/gcp/deploy.sh --admin you@example.com --config examples/config/vertex-eu.toml
PROJECT=my-project deploy/gcp/team.sh add colleague@example.com
PROJECT=my-project deploy/gcp/teardown.sh
```

New versions reach the deployment as releases, cut from `main` with the Release workflow; see
[`docs/development.md`](docs/development.md#releases).

Members use the web UI at the service's address: start a run from a goal, watch its progress,
read its research overview and the latest meta-review feedback on the run page (or why there is
no overview yet), steer it, read each hypothesis with its reviews, matches, rating history,
lineage, sources and provenance (all labelled unverified), follow the tournament, and export the
results. Sources that
the models cite by id inside the text are shown by title, linked to the source; an id that no
retrieved source has reads "unavailable source". Hypotheses named by id in the text are likewise
shown by title, linked to their page, or as "unavailable hypothesis". A research direction the Proximity agent could not
name reads "Unlabelled direction N".

A member can choose a Gemini model for each agent of a new run; agents left alone use the
deployment's default, and the run keeps its models until it ends. An administrator decides which
models are offered, on the "Allowed models" screen, which lists the current Gemini models without
any extra configuration; until then runs use the defaults. The safety
screen always uses the deployment's model. See
[`docs/models.md`](docs/models.md#choosing-models-for-one-run).

Every run has a budget (the team's default unless the member sets one), and a team-wide monthly
cap (20 USD by default) refuses new runs and stops running ones once it is reached. Every member
can see every run; only its owner or an administrator can change it. Resources, permissions,
costs at rest and teardown are in [`deploy/gcp/README.md`](deploy/gcp/README.md); the API is in
[`specs/003-gcp-team-workers/contracts/api.md`](specs/003-gcp-team-workers/contracts/api.md).

## How it works

![Agents setup: the scientist drives the supervisor through the CLI; the supervisor dispatches tasks to six specialized agents, which call per-agent model providers and literature sources and write to the SQLite workspace](docs/diagrams/agents-setup.drawio.svg)

- **Supervisor** turns the goal into a run configuration (criteria, budget, models) and drives agent
  tasks through a persisted queue with bounded concurrency; runs resume after an interruption.
- **Generation** proposes hypotheses by literature exploration and simulated debate.
- **Reflection** peer-reviews each one for correctness, novelty, quality, testability and safety,
  and rates how strong its literature evidence is.
- **Ranking** runs an Elo tournament: single-turn comparisons, and multi-turn debates at the top.
- **Proximity** clusters the hypotheses by similarity, so near-duplicates do not crowd the
  tournament and the overview can report distinct directions. Closeness is measured by embeddings
  when an embedding profile is configured, by TF-IDF otherwise, or by the model itself with
  `similarity = "model_judged"` — see [`docs/models.md`](docs/models.md).
- **Evolution** improves the leaders and the scientist's own picks: sharpening a hypothesis,
  combining two, or taking a deliberately out-of-box angle. Every child keeps its parents, so
  `hypotheses show` traces where an idea came from.
- **Meta-review** reads the accumulated reviews each iteration and writes the feedback that steers
  the next one, then the final research overview and its directions. Your own reviews and marks get
  their own section, so the agents' reviews never crowd them out.
- Each iteration runs that loop — generate, review, cluster, evolve, rank — until a budget limit or
  the iteration count is reached, or you pause it.
- Everything is persisted in SQLite: hypotheses with full provenance, reviews, matches, retrieved
  sources and every model call with its tokens, duration and cost. One workspace is one directory,
  so a run can be inspected, resumed or steered from another terminal while it executes.

![Run flow: goal, safety screen, run plan and run start, then iterations of generation, reflection, proximity, ranking and evolution, deep verification and meta-review, until a budget limit, the iteration limit, a stable leaderboard or a pause ends the run with a research overview](docs/diagrams/run-flow.drawio.svg)

The diagrams are editable draw.io files: open a `docs/diagrams/*.drawio.svg` file in
[draw.io](https://app.diagrams.net) or the VS Code Draw.io extension, edit it, and save it in
place. The same file is the image the README shows.

## Does it actually help?

The engine's mechanical claims are checked by the test suite and by the quickstart walkthrough,
which drives the real CLI against local stub servers so every scenario can be run without
credentials:

```bash
uv run python scripts/quickstart_walkthrough.py
```

Whether the loop produces *better science* than asking the same model once is a separate question
that no test can settle. [`docs/evaluation.md`](docs/evaluation.md) is the pre-registered protocol
for putting it to domain experts: blinded side-by-side comparisons, a fixed analysis, and a
published result whether it passes or fails. It has not been run yet, so the repository makes no
claim about hypothesis quality.

## Where things are

| Path | What it holds |
|---|---|
| `src/co_scientist/agents/` | The six agents, one module each |
| `src/co_scientist/supervisor/` | The run loop, task queue and budget tracking |
| `src/co_scientist/providers/` | Provider adapters, the capability check and the tool loop |
| `src/co_scientist/memory/` | The SQLite workspace |
| `src/co_scientist/steering.py`, `cli.py`, `export.py`, `views.py` | Scientist steering, the CLI, exports and the views the CLI and API share |
| `src/co_scientist/hosted/` | The team deployment: API, run workers, storage, access, and the web UI (`hosted/ui/`) |
| `deploy/gcp/` | Deployment, team access and teardown scripts for Google Cloud |
| `docs/models.md`, `docs/evaluation.md` | Model configuration; the evaluation protocol |
| `docs/development.md` | Local checks and how CI works |
| `docs/diagrams/` | The draw.io diagrams of the agents setup and the run flow |
| `examples/config/` | A mixed hosted/on-prem config and an air-gapped one |
| `scripts/` | The offline walkthrough and the evaluation-packet builder |
| `specs/001-hypothesis-engine/` | Spec, plan, data model, contracts and tasks |

## Spec-driven development

This repository uses [GitHub Spec Kit](https://github.com/github/spec-kit).

- Constitution: [`.specify/memory/constitution.md`](.specify/memory/constitution.md)
- Feature specs: [`specs/`](specs/)
- Claude Code skills: `/speckit-specify`, `/speckit-clarify`, `/speckit-plan`, `/speckit-tasks`,
  `/speckit-analyze`, `/speckit-implement` (in `.claude/skills/`)

Changes start from the spec: update it, re-plan, regenerate tasks, then implement.

Every pull request must pass the `check` job in CI (lint, format, strict type check and the offline
test suite) and the `gitleaks` secret scan. [`docs/development.md`](docs/development.md) has the commands to run them locally and
explains how CI is set up.
[`CONTRIBUTING.md`](CONTRIBUTING.md) describes the contribution process, and
[`CLAUDE.md`](CLAUDE.md) holds the standing instructions for Claude Code.

## Licence

Copyright (c) 2026 palgang. All rights reserved. This repository is publicly visible, but no
licence is granted: you may not use, copy, modify, distribute or deploy the code without the
copyright holder's prior written permission. See [`LICENSE`](LICENSE).
