# Contributing to Co-Scientist

Thanks for helping. This page covers the process; the exact commands and how CI behaves are in
[`docs/development.md`](docs/development.md), and the rules every change must follow are in the
[project constitution](.specify/memory/constitution.md). Where they differ from this page, they
win.

The project is proprietary: see [`LICENSE`](LICENSE). Using the code, including to contribute,
needs the copyright holder's prior written permission, and a contribution is accepted only on
terms agreed with the copyright holder.

## Local setup

You need Python 3.12+ and [uv](https://docs.astral.sh/uv/). CI pins a specific uv version
(see [Continuous integration](docs/development.md#continuous-integration)); a different version
usually works, but use the pinned one if the lock file or a check behaves differently.

```bash
git clone https://github.com/palgang/co-scientist.git
cd co-scientist
uv sync --locked --all-extras
```

The test suite needs no API keys and makes no network calls. You only need provider credentials
to run the CLI against real models (see [`docs/models.md`](docs/models.md)) or the opt-in live
tests.

## Workflow

1. **Start from an issue or a spec.** Behaviour changes need a specification (see below). Open
   an issue first for anything larger than a small fix, so the approach can be agreed; see
   [Issues and specifications](#issues-and-specifications).
2. **Branch** from an up-to-date `main` (names below). Never commit directly to `main`.
3. **Write the failing test first**, then the code that makes it pass.
4. **Run the local checks** in [`docs/development.md`](docs/development.md#local-checks), the
   same sequence CI runs.
5. **Update the docs** that describe what you changed, in the same pull request.
6. **Open a pull request** using the template, and respond to review.

## Specification-driven development

This repository uses [GitHub Spec Kit](https://github.com/github/spec-kit). Specs live in
`specs/NNN-feature-name/` with their plan, data model, contracts and `tasks.md`. New features
go through `/speckit-specify` → `/speckit-clarify` (optional) → `/speckit-plan` →
`/speckit-tasks` → `/speckit-analyze` (optional) → `/speckit-implement`; the skills are in
`.claude/skills/`. To change existing behaviour, update the spec first, then the plan and tasks,
then the code. Each plan passes the constitution's Constitution Check before implementation.

Changes that leave application behaviour unchanged (CI, tooling, documentation) need no spec;
the pull request says so instead of linking one. The constitution itself changes only through
`/speckit-constitution`, in a pull request of its own that states the rationale.

## Issues and specifications

GitHub Issues and Spec Kit do different jobs. An issue records a need: a bug, a feature request
or maintenance work, with the outcome and acceptance criteria someone wants. A spec in
`specs/NNN-feature-name/` records how a behaviour change is specified, designed and broken into
tasks. Issues are where work is proposed, discussed and tracked; specs are where behaviour is
defined.

Open issues with the forms in the issue chooser: **Bug report**, **Feature request** or
**Maintenance**. Blank issues are turned off. Report security vulnerabilities privately, as
[`SECURITY.md`](SECURITY.md) describes, never in an issue. Issues are public, so leave out
credentials, private or unpublished research data and unsanitized logs.

### Labels

The bug form applies `bug`, the feature form `enhancement` and the maintenance form
`maintenance`. Maintainers add the rest during triage:

| Group | Labels |
|---|---|
| Type | `bug`, `enhancement`, `maintenance`, `documentation` |
| Work kind | `tech-debt`, `testing` |
| Component | `area: cli`, `area: supervisor`, `area: safety`, `area: agents`, `area: ranking`, `area: literature`, `area: providers`, `area: persistence` |
| Review requirement | `needs-spec` (changes behaviour without a spec yet), `sensitive-change` (touches an area `CLAUDE.md` lists as sensitive) |
| Dependabot | `dependencies`, `github_actions` (applied automatically) |
| Triage | `duplicate`, `invalid`, `wontfix`, `question`, `good first issue`, `help wanted` |

Priority, effort and status belong in GitHub Projects fields, not labels. The bug form's
**Component** dropdown has exactly one option per `area:` label, plus "Not sure": when you add,
rename or remove either, change the other in the same pull request. Labels are repository
settings, so the pull request lists the label changes for a maintainer to make.

### When a change needs a specification

The constitution's rule decides, not the issue type:

| The change | Needs a spec? | Needs an issue? |
|---|---|---|
| Changes application behaviour: a new feature, a changed CLI, a changed agent contract or persisted schema | Yes: a new spec, or an update to the spec that covers it, before code | Yes, normally a feature request |
| Fixes a bug, where the spec already states the correct behaviour | No new spec; link the requirement the fix restores | For anything beyond a small, obvious fix |
| Fixes a bug where the spec is silent or wrong about the correct behaviour | Yes: update the spec first, because the fix defines behaviour | Yes |
| Leaves behaviour unchanged: refactoring, tests, documentation, CI, tooling, dependencies | No; the PR says "No spec: behaviour-neutral" | Only when the work is worth tracking or discussing first |

No issue is needed for a typo, a broken link, a one-line fix that is obvious from the diff, or
a Dependabot pull request.

### One issue per outcome, not per task

A feature issue tracks the whole feature. Once the spec exists, its `tasks.md` is the task list:
do not copy individual Spec Kit tasks (`T042`) into separate issues, because the two lists drift
apart. Instead:

- link the spec directory from the feature issue, and the issue from the spec's pull request;
- refer to tasks by ID in commits and pull requests (`T040–T042`), not by opening issues for them;
- open a separate issue only for work that falls outside the current spec's tasks, such as a bug
  found in shipped behaviour, maintenance work, or a follow-up the spec deliberately excluded.

### Referencing issues from branches and pull requests

- Branches under `<type>/` may start their description with the issue number:
  `fix/123-arxiv-timeout`. Spec Kit branches keep their `NNN-feature-name` form, whose number is
  the spec's, not the issue's, and session-assigned `claude/...` branches keep their name; link
  the issue from the pull request instead.
- Commit messages may reference the issue with `#123` in the body.
- The pull request's **Related issue** line says how it relates to the issue:
  - `Closes #123` (or `Fixes #123`) only when the pull request meets every acceptance
    criterion in the issue. GitHub then closes the issue when the pull request merges into
    `main`.
  - `Part of #123` when it delivers only some of them, for example one slice of a spec's tasks.
    The issue stays open.
  - `N/A` when there is no issue.
- The same line moves the issue on the project board: a spec pull request puts it in Specifying,
  a draft in In progress, a ready pull request in In review, and the merge in Verification
  (`Closes`) or back to In progress (`Part of`). Ready and Done are set by hand. See
  [Project board status](docs/development.md#project-board-status).

### Incomplete acceptance criteria

If a pull request does not meet every acceptance criterion of its issue, say so rather than
closing the issue: use `Part of #123`, list each criterion under **Acceptance criteria and
verification** as met, not met or not verified, and say what remains under **Known limitations
and outstanding work**. If the criteria themselves are missing, untestable or contradict the
spec, ask in the issue before implementing, and update the issue (or the spec, for behaviour)
once it is settled.

### Deferred review findings

A review finding that is valid but out of scope for the pull request is recorded, not dropped
and not fixed silently:

1. Note it in the pull request's **Known limitations and outstanding work** section, one line
   each, with file and line where known.
2. If it belongs to the active spec's remaining work, add or update a task in that spec's
   `tasks.md` (in this pull request or the next one on the feature). Otherwise open a bug or
   maintenance issue that links the pull request and review comment.
3. Reply to the review comment with where the finding now lives.

## Branch names

Every branch follows one of these patterns, in lowercase with words joined by hyphens:

| Kind of work | Pattern | Example |
|---|---|---|
| A Spec Kit feature | `NNN-feature-name`, matching its `specs/` directory | `002-lab-protocols` |
| Anything else | `<type>/<short-description>` with type `fix`, `docs`, `ci`, `chore` or `refactor`, optionally starting with the issue number | `fix/arxiv-timeout`, `fix/123-arxiv-timeout` |
| Claude Code sessions | `claude/<topic>`, or the branch the session assigns | `claude/pr-template` |

Dependabot creates its own `dependabot/...` branches.

## Commit messages

- One subject line in the imperative mood, sentence case, no trailing period, about 72
  characters at most: `Parse arXiv responses with defusedxml`.
- A body, after a blank line, when the reason is not obvious: what changed and why, wrapped at
  about 72 characters. Reference issues with `#123`.
- No conventional-commit prefixes, except those Dependabot uses (`ci:`, `deps:`, `deps-dev:`).
- Keep `pyproject.toml` and `uv.lock` changes in the same commit.

## Testing expectations

- New behaviour starts with a failing test. Contract tests cover agent interfaces and persisted
  record schemas; ranking and tournament logic has pure unit tests.
- Tests run offline and deterministically, using recorded responses, the fake model provider and
  local stub servers. No real network, unseeded randomness or credentials.
- Tests marked `live` call real model APIs and are skipped unless you pass `pytest --live`. Run
  them yourself, with your own credentials, when a change needs them, and say so in the PR.
- Coverage is reported, not enforced; see [Test coverage](docs/development.md#test-coverage).

## Pull requests

- Keep each pull request focused on one change. Leave unrelated refactoring for its own PR.
- Fill in the [template](.github/pull_request_template.md). Mark sections that do not apply as
  N/A; a small change needs only a few lines. Report the results you actually got, separate
  what you ran locally from what CI will run, and tick only boxes for checks you ran.
- To merge, `main` requires the `check` and `gitleaks` status checks to pass on a branch that
  is up to date with `main`. The other security jobs and the Claude review are advisory: a red
  one does not block merging, but read it first. See
  [Continuous integration](docs/development.md#continuous-integration) and
  [Security checks](docs/development.md#security-checks).
- Changes to `.github/workflows/`, `.github/security/`, `.github/dependabot.yml`, `CODEOWNERS` or
  `scripts/security_report.py` request a review from the code owner.
- Pull requests are merged by hand by a maintainer. Auto-merge is not used.
- A merge does not deploy. Merged pull requests ship together in the next
  [release](docs/development.md#releases), whose notes are built from their titles and labels, so
  write the title for someone reading those notes.

## Security considerations

- Never commit secrets. API keys come from the environment or the provider's credential chain
  and must not appear in code, logs, test recordings or run records. If one leaks, revoke it
  first; see [Gitleaks](docs/development.md#gitleaks).
- Call out, in the PR's risk section, any change to credentials or network access, the database
  schema or persisted state, safety screening, budget enforcement, GitHub Actions permissions,
  dependencies, or the constitution.
- Safety screening of research goals and hypotheses must never become bypassable through a
  configuration or development flag (constitution, Principle III).
- Do not post details of a suspected vulnerability in a public issue or pull request. Report
  it privately as described in [`SECURITY.md`](SECURITY.md).

## Definition of done

A change is done when:

1. its spec and `tasks.md` reflect it, or the PR explains why it needs no spec;
2. tests were written first, and the full local check sequence passes;
3. the documentation that describes it is updated;
4. sensitive changes are flagged in the PR;
5. the pull request is filled in from real results, and its required checks pass in CI.
