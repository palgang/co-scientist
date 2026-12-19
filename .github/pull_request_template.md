<!--
Fill in what applies and write "N/A" (with a few words why, if not obvious) for the rest.
A small docs or tooling change can answer most sections with one line.
Report what actually happened: leave a box unticked if you did not run that check.
-->

## Summary and motivation

<!-- What changes, and why. One short paragraph is enough for a small change. -->

**Related issue:** <!-- "Closes #123", "Part of #123", or N/A -->

**Spec and tasks:** <!-- e.g. specs/001-hypothesis-engine/spec.md (FR-012), tasks T040–T042; or "No spec: CI/docs only, no behaviour change" -->

## Implementation decisions

<!-- Choices a reviewer should know about: alternatives rejected, trade-offs, Complexity Tracking entries. N/A for trivial changes. -->

## Acceptance criteria and verification

<!-- The spec's acceptance scenarios or this PR's own criteria, and how each was checked. -->

### Run locally

<!-- Tick only what you ran on this branch, and paste the actual result (e.g. "312 passed, 3 skipped"). -->

- [ ] `uv sync --locked --all-extras`
- [ ] `uv run --locked ruff check .` and `uv run --locked ruff format --check .`
- [ ] `uv run --locked mypy`
- [ ] `uv run --locked pytest` (offline): result:
- [ ] `uv build --clear` and `scripts/verify_package.sh dist`
- [ ] Security checks from `docs/development.md` (if security-relevant): result:
- [ ] Live tests (`pytest --live`), only with explicit authorization: result:
- [ ] Other (manual CLI run, walkthrough, …):

### Expected in CI

<!-- These run on GitHub; do not tick them here. Note anything you expect to fail and why. -->

- Required: `check` (CI) and `gitleaks` (security workflow).
- Advisory: `ruff-security`, `pip-audit`, `summary`, Claude review.

## Risk

**Classification:** <!-- low | medium | high -->

<!-- Why. Flag any change to: credentials or network access; database schema or persisted state;
safety controls; budget enforcement; GitHub Actions or their permissions; dependencies; the
constitution. -->

**Security and privacy:** <!-- N/A or details: secrets, untrusted input, data leaving the machine -->

**Backward compatibility:** <!-- N/A or what breaks for users, configs or existing workspaces -->

**Database migration:** <!-- N/A, or the schema version change and its migration / documented incompatibility -->

## Documentation

<!-- Docs, README, spec or tasks.md updated in this PR, or N/A. -->

## Known limitations and outstanding work

<!-- Unverified assumptions, follow-ups, checks only CI can run, findings left for another PR. "None" is a valid answer. -->
