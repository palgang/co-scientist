# Development

## Local checks

These are the same commands CI runs, in the same order:

```bash
uv sync --locked --all-extras
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
uv run --locked pytest
```

`--locked` makes uv fail when `uv.lock` no longer matches `pyproject.toml`, instead of quietly
re-resolving. After changing dependencies in `pyproject.toml`, run `uv lock` and commit the updated
`uv.lock` in the same change.

The test suite runs offline. Tests that call real model APIs are marked `live` and skipped unless
`pytest --live` is given; run those yourself, with your own credentials, when a change needs them.

## Continuous integration

CI is one GitHub Actions workflow, [`.github/workflows/ci.yml`](../.github/workflows/ci.yml), with
one job, `check`.

- **Required check.** The branch ruleset on `main` requires the `check` job. Its job id is the
  check's name, so it must not be renamed, removed or given a `name:`. New checks go in as steps
  of `check`, not as new jobs, unless the ruleset is updated at the same time.
- **When it runs.** On every pull request, and on every push to `main`. There are no path or branch
  filters on pull requests: a run that a filter skips never reports `check`, and a required check
  that never reports leaves the pull request pending for good.
- **What it runs.** A locked dependency install, then Ruff lint, Ruff format, strict mypy and the
  offline pytest suite, each as its own step, all through `uv run --locked`.
- **Offline.** The job receives no secrets and no model provider credentials, and never passes
  `--live` to pytest, so it makes no model API calls. Live tests are run by hand.
- **Permissions.** The workflow token is read-only (`contents: read`), and the checkout does not
  keep the token in the local git config (`persist-credentials: false`).
- **Cancelling superseded runs.** A new push to a pull request cancels that pull request's
  run still in progress. Runs for other pull requests are not affected, and runs for pushes to
  `main` are never cancelled or replaced, so every commit on `main` gets a full result.
- **Timeout.** The job stops after 15 minutes. A normal run takes a few minutes; a run that hits
  the limit has hung, most likely on a test that waits on the network.
- **Caching.** `setup-uv` caches uv's download cache, keyed on `uv.lock` and `pyproject.toml` (plus
  OS and Python version), and prunes pre-built wheels before saving, as uv recommends for CI. The
  virtual environment itself is not cached: `uv sync` rebuilds it from the cache each run. A pull
  request's cache is only visible to that pull request; runs on `main` save the cache every pull
  request can restore.
- **Pinned versions.** Every action in every workflow is pinned to a full commit SHA, with its
  release tag in a comment, and uv itself is pinned through `setup-uv`'s `version` input in
  `ci.yml`. Dependabot ([`.github/dependabot.yml`](../.github/dependabot.yml)) checks the action
  pins weekly, proposes a release only once it is at least 7 days old, and opens one grouped pull
  request (`ci:` prefix) that updates the SHAs and their tag comments together; before merging it,
  check that each new commit is on the action's default or release branch and that GitHub shows it
  as verified. Dependabot does not update the uv `version` input: bump that by hand, run the local
  checks with the new uv, and check `uv lock --check`.

## Other workflows

`claude.yml` (answers `@claude` mentions) and `claude-code-review.yml` (reviews each pull request)
run Claude Code and need a `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY` repository secret. They
are not required checks and are separate from `check`, which stays offline. Pull requests opened by
Dependabot don't receive repository secrets, so the review job is expected to fail on them; that
doesn't block merging, and `check` still runs normally.
