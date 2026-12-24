# Development

## Local checks

These are the same commands CI runs, in the same order:

```bash
uv sync --locked --all-extras
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
uv run --locked pytest --cov --cov-report=term-missing --cov-report=xml --cov-report=html
uv run --locked python scripts/coverage_summary.py coverage-reports/coverage.xml
uv build --clear
scripts/verify_package.sh dist
```

`--locked` makes uv fail when `uv.lock` no longer matches `pyproject.toml`, instead of quietly
re-resolving. After changing dependencies in `pyproject.toml`, run `uv lock` and commit the updated
`uv.lock` in the same change.

The test suite runs offline. Tests that call real model APIs are marked `live` and skipped unless
`pytest --live` is given; run those yourself, with your own credentials, when a change needs them.

### Running the team API locally

The `hosted` extra (FastAPI, uvicorn and the Vertex client) serves the team API. Without GCP,
point it at a local folder as its bucket and give it a fixed development user, which is refused
with a Cloud Storage bucket:

```bash
CO_SCIENTIST_HOSTED_STORE=file:///tmp/cs-bucket CO_SCIENTIST_DEV_USER=you@example.com \
CO_SCIENTIST_ADMINS=you@example.com uv run --locked co-scientist hosted serve
```

Runs started through it are worked on by local `co-scientist hosted worker` processes, which call
the configured models (pass `--config` before `hosted`). The environment variables are listed in
`src/co_scientist/hosted/runtime.py`. Deployment to GCP is in
[`deploy/gcp/README.md`](../deploy/gcp/README.md).

### Web UI tests

The web UI (`src/co_scientist/hosted/ui/`) is plain JavaScript modules with no build step or npm
packages. Its rendering and client logic are tested with Node's built-in runner, which
`tests/ui/test_ui_js.py` starts from pytest, so the normal test command covers them; it needs
Node 20 or later (GitHub's Ubuntu runners include it; without Node the test is skipped locally and
fails in CI). To run them alone: `node --test tests/ui/js/*.test.mjs`. A browser walkthrough
against a running API is `NODE_PATH=$(npm root -g) node tests/ui/walkthrough.mjs URL OUTDIR`
(needs Playwright); it is not part of CI.

### Test coverage

`pytest-cov` measures line and branch coverage of `src/co_scientist` only; the settings are under
`[tool.coverage.*]` in `pyproject.toml`. Plain `uv run --locked pytest` does not measure coverage;
add `--cov` (and the `--cov-report` options above) to get it. The terminal report lists the
missing lines and branches of each file, and its `Cover` column combines lines and branches;
`scripts/coverage_summary.py` reports the two separately. The XML report and the HTML report
(open `coverage-reports/html/index.html`) go to `coverage-reports/`, which git ignores.

There is no minimum coverage, so a drop in coverage never fails a check, and no module is
excluded from measurement: a module no test imports shows up at 0%. Lines marked
`# pragma: no cover` are the only exclusions.

### Package verification

`uv build --clear` writes the sdist and a wheel built from it to `dist/`.
`scripts/verify_package.sh` then installs that wheel, without extras and with its dependencies
pinned to `uv.lock`, into a new virtual environment in a temporary directory, and runs
`co-scientist --help` from that directory with only `PATH` and `HOME` set. So the check fails if
the wheel is missing a module the CLI imports, if the base install needs an optional provider
package such as `google-genai`, or if the CLI needs an API key just to start. It also checks that
`co_scientist` was imported from the new environment and not from `./src`.

The build backend, `hatchling`, is not in `uv.lock`: `uv build` installs the newest release that
`[build-system] requires` allows, in an isolated build environment.

## Continuous integration

CI is one GitHub Actions workflow, [`.github/workflows/ci.yml`](../.github/workflows/ci.yml), with
one job, `check`. The security checks run in a separate workflow, described under
[Security checks](#security-checks).

- **Required check.** The branch ruleset on `main` requires the `check` job (and the `gitleaks`
  job of the security workflow; see [Security checks](#security-checks)). Its job id is the
  check's name, so it must not be renamed, removed or given a `name:`. New checks go in as steps
  of `check`, not as new jobs, unless the ruleset is updated at the same time.
- **When it runs.** On every pull request, and on every push to `main`. There are no path or branch
  filters on pull requests: a run that a filter skips never reports `check`, and a required check
  that never reports leaves the pull request pending for good.
- **What it runs.** A locked dependency install, then Ruff lint, Ruff format, strict mypy, the
  offline pytest suite with coverage, a coverage summary, the coverage report upload, the package
  build and the package verification, each as its own step. The checks and tests run through
  `uv run --locked`.
- **Coverage reports.** The job page's summary shows line and branch coverage in total, per
  package and per file. The HTML and XML reports are uploaded as the `coverage-reports` artifact
  of the run, kept for 14 days. Both steps also run when tests fail, so a failing run keeps its
  reports, and the job still fails. Coverage goes nowhere outside GitHub Actions.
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
  checks with the new uv, and check `uv lock --check`. The Gitleaks binary of the security
  workflow is pinned by version and SHA-256 checksum, and is also updated by hand (see
  [Updating Gitleaks](#updating-gitleaks)). Python dependencies are covered under
  [Dependency maintenance](#dependency-maintenance).

## Dependency maintenance

Dependabot ([`.github/dependabot.yml`](../.github/dependabot.yml)) proposes dependency changes as
pull requests. Nothing is merged automatically: every Dependabot pull request is reviewed and
merged by hand, after `check` passes.

It covers two ecosystems at the repository root, and one CI tool:

- **GitHub Actions** (`github-actions`): the SHA pins in `.github/workflows/`, as described under
  [Continuous integration](#continuous-integration). Prefix `ci:`.
- **Python** (`uv`): `pyproject.toml` and `uv.lock`. This includes the runtime `dependencies`, the
  optional `gemini`, `vertex` and `hosted` extras under `[project.optional-dependencies]`, and the `dev` group under
  `[dependency-groups]`. Prefixes: `deps:` for runtime and optional dependencies, and
  `deps-dev:` for the dev group.
- **pip-audit** (`pip`, in `.github/security/pip-audit/`): the hash-pinned requirements of the
  dependency auditor that the security workflow runs (see [pip-audit](#pip-audit)). One grouped
  weekly pull request, seven-day cooldown, prefix `ci:`.

Dependabot opens two kinds of pull request, and they follow different rules.

### Security updates

When a dependency in `uv.lock` (direct or transitive) or a pinned action has a published
advisory with a fixed version, Dependabot raises an alert and opens a security update pull request
for it. Dependabot security updates are enabled in the repository settings; they need no entry in
`dependabot.yml`, and the settings there that only apply to version updates don't hold them back
(this is GitHub's documented behaviour as of December 2026):

- **No cooldown.** A security fix is proposed as soon as it is available, not seven days later.
- **Not grouped.** Each vulnerable dependency gets its own pull request, even when its fix is a
  minor or patch release that a version update would group.
- **Separate limit.** They don't count toward the limit of five open Python version updates;
  GitHub applies its own fixed limit of ten open security updates.
- They do use the `deps:` / `deps-dev:` prefixes and the `increase-if-necessary` strategy.

Review and merge these first. If one fails `check`, fix forward in the same pull request or a new
one, instead of leaving the alert open.

### Version updates

Routine version updates keep dependencies current when nothing is known to be wrong. For Python:

- **Weekly.** Dependabot checks once a week.
- **Seven-day cooldown.** A release is proposed only once it is at least seven days old, so a
  broken or compromised release has time to be noticed and pulled first.
- **Minor and patch updates are grouped.** All of them (runtime, optional and dev) go into one
  pull request, `python-minor-patch`, which Dependabot keeps up to date until it is merged.
- **Major updates are separate.** Each major upgrade gets its own pull request. Read the release
  notes and changelog before merging one; a major upgrade of a provider SDK (`anthropic`, `openai`,
  `google-genai`) or of `pydantic` can change behaviour that the offline test suite fakes out, so
  run the relevant `--live` tests by hand too.
- **At most five open.** Dependabot stops opening Python version updates while five are open,
  until some are merged or closed.
- **Direct dependencies only.** Version updates propose new versions of the packages named in
  `pyproject.toml`. Transitive dependencies in `uv.lock` move when a direct update needs them to,
  or through a security update. To refresh them all on purpose, run `uv lock --upgrade` in a
  normal pull request.

**Minimum versions stay put.** The uv entry sets `versioning-strategy: increase-if-necessary`. The
requirements in `pyproject.toml` are lower bounds (`anthropic>=2.21`), and a new release almost
always satisfies them, so a typical Python pull request changes only the pinned version in
`uv.lock`, and the floors that users of the package see stay where they are. Dependabot edits a
requirement in `pyproject.toml` only when it excludes the new release. Raise a floor by hand, in a
normal pull request, when the code starts to need a newer version of a dependency.

When a pull request does change `pyproject.toml`, it changes `uv.lock` in the same commit. `check`
installs with `--locked`, so a pull request whose lock file doesn't match `pyproject.toml` fails.

Dependabot runs its own copy of uv, which can differ from the version pinned in `ci.yml`
(Dependabot used 0.13.7 when this was set up; CI pins 0.14.0). Both read and write the same lock
file format (`version = 1`, `revision = 5`) today. If a Dependabot pull request ever rewrites the
lock file's header or `check` reports a lock mismatch, re-lock locally with the pinned uv
(`uv lock`) and push the result to the pull request branch.

Dependabot does not update:

- the uv version pinned in `ci.yml` (bump it by hand, as described under
  [Continuous integration](#continuous-integration));
- the build backend, `hatchling`, which `[build-system] requires` leaves unpinned and which is not
  in `uv.lock`;
- the Python version (`requires-python`, `python-version` in `ci.yml`).

The Claude review workflow fails on Dependabot pull requests because they receive no repository
secrets (see [Other workflows](#other-workflows)); that is expected and doesn't block merging.

## Security checks

[`.github/workflows/security.yml`](../.github/workflows/security.yml) runs three security tools,
each in its own job, plus a `summary` job that puts their results in one table:

| Job | Tool | Looks for |
| --- | --- | --- |
| `ruff-security` | Ruff, S rules (flake8-bandit) | Risky code patterns in `src/co_scientist` |
| `gitleaks` | Gitleaks CLI | Credentials committed to git history |
| `pip-audit` | pip-audit | Published advisories for the packages pinned in `uv.lock` |

- **When it runs.** On pull requests into `main`, on pushes to `main`, every Monday at 05:23 UTC,
  and by hand from the Actions tab (Run workflow). The weekly run catches advisories published
  since the last change and scans the full git history for secrets. GitHub turns scheduled runs
  off after 60 days without repository activity; re-enable the workflow from the Actions tab if
  that happens.
- **Required: `gitleaks` only.** Since 2026-12-19 the branch ruleset on `main` requires the
  `gitleaks` job, next to `check`, so a pull request with a secret finding or a failed scan cannot
  merge. Its job id is the check's name: do not rename it, remove it or give it a `name:`
  without updating the ruleset in the same change. It always reports on pull requests into
  `main`, because the workflow has no path filters and the job needs no secrets (so Dependabot
  pull requests get it too). `ruff-security`, `pip-audit` and `summary` are not required: a red
  one does not block merging, but read its summary before merging anyway. The plan is to
  require `pip-audit` after a few weeks of clean weekly runs, and `ruff-security` once its
  baseline is cleared.
- **Offline from model providers.** The workflow gets no secrets and no model provider
  credentials, never installs or runs the application, and never runs tests. Its only network
  access is GitHub (checkout, the Gitleaks download), PyPI (package installs and pip-audit's
  advisory lookups) and the uv cache.
- **Hardening.** The same conventions as `ci.yml`: a read-only token (`contents: read`; the
  `summary` job has no permissions at all), `persist-credentials: false`, actions pinned to full
  commit SHAs, uv pinned to the same version as CI, per-job timeouts (10 minutes, 15 for
  Gitleaks, 5 for the summary), and the same concurrency rule (a new push to a pull request
  cancels that pull request's older run; runs on `main`, scheduled and manual runs are never
  cancelled). Values from the triggering event reach scripts through environment variables,
  never inlined into them.
- **Code owners.** A pull request can weaken a check in the same change that the check runs
  on, since `pull_request` workflows run the pull request's own copy of the workflow and
  scripts. [`.github/CODEOWNERS`](../.github/CODEOWNERS) therefore names an owner for
  `.github/workflows/`, `.github/security/`, `.github/dependabot.yml`, `CODEOWNERS` itself,
  `scripts/security_report.py` and `scripts/project_status.py`, so GitHub asks the owner to
  review every pull request that touches them (from Dependabot, Claude or anyone else). The
  ruleset on `main` does not require code owner approval, so this does not block a merge;
  adding that rule would also stop the owner from merging their own pull requests to these
  files without a second reviewer.

### Reading the results

Each job's summary (on the run page, below the job graph) starts with one of four results.
`scripts/security_report.py` reads the tool's report and exit code and decides which:

| Result | Meaning | Job |
| --- | --- | --- |
| ✅ Clean | The tool ran completely and found nothing. | passes |
| ⚠️ Potential findings requiring review | Only findings that were already reviewed and recorded (the Ruff baseline), or a pull request that changes the Gitleaks ignore or config files. | passes |
| ❌ Security findings | A secret, a known vulnerability, a new Ruff S finding, or an out-of-date Ruff baseline. | fails |
| 💥 Tool execution failure | The tool crashed, logged an error, wrote no report or an unreadable one, gave an exit code that contradicts its report, left some locked packages unaudited, or produced an unredacted Gitleaks report. The result says nothing about security either way. | fails |

A job never passes because its tool failed: there is no `continue-on-error` anywhere. The
`summary` job fails whenever any of the three jobs did not succeed, and also reports a job that
failed before its report step (for example a checksum mismatch) as a tool execution failure.

### Ruff security rules

Ruff's S rules flag patterns that are often, but not always, security problems: `assert` used
as a check, `subprocess` with a shell, unsafe XML parsing or deserialization, hard-coded
passwords, weak random numbers and so on. They are heuristics, so every finding needs a person's
judgment. The job runs the Ruff version pinned in `uv.lock` with `--select S` on
`src/co_scientist` only; the `ruff check .` step of `check` is unaffected (it does not select
S). Tests, `scripts/` and `examples/` are not scanned: tests use `assert` throughout, and the
scripts are development tools that don't ship.

Run it locally:

```bash
uv run --locked ruff check --select S src/co_scientist
```

or exactly as CI does, with the baseline applied:

```bash
uv run --locked ruff check --select S --no-fix --output-format json \
  --output-file /tmp/ruff-s.json src/co_scientist; \
uv run --locked python scripts/security_report.py ruff /tmp/ruff-s.json \
  --exit-code $? --baseline .github/security/ruff-s-baseline.toml
```

**The baseline.** [`.github/security/ruff-s-baseline.toml`](../.github/security/ruff-s-baseline.toml)
lists the findings that were reviewed, one entry per finding, each with a reason. An entry
matches a finding with the same rule, file and source line (wherever the line moves in the
file). The job fails on a finding that has no entry, and on an entry that no longer matches
any finding, so the baseline can only shrink silently by being edited. Matched findings are
still listed in the summary as potential findings requiring review. The baseline adds no
`# noqa` comment and no Ruff configuration, so `ruff check --select S` still reports them
everywhere else.

The baseline was established on 2026-12-19 with Ruff 0.17.7 with eight findings. The S314
finding (`xml.etree` on arXiv responses) was then fixed by parsing them with `defusedxml`,
which refuses entity declarations and external references. Seven remain:

| Rule | Where | Assessment | Proposed action |
| --- | --- | --- | --- |
| S101 `assert` | `literature/__init__.py`, `providers/structured.py`, `providers/tool_loop.py`, `supervisor/supervisor.py` | Type narrowing for mypy, not a security check; each holds by construction. `python -O` would remove them. | Replace each with an explicit `raise`, then delete the entry. |
| S105 hard-coded password | `models/review.py` (`ReviewVerdict.PASS = "pass"`) | False positive: an enum value, not a credential. | Narrow exception: `# noqa: S105` on that line. |
| S311 non-cryptographic random | `ranking/pairing.py`, `supervisor/supervisor.py` | False positive: seeded `random.Random` for reproducible tournament pairing (Principle V). Nothing secret is derived from it. | Narrow exception: `# noqa: S311` on each line. |

None of the proposed changes has been made: they change application code and are left to their
own pull requests.

**Investigating a new finding.** Open the rule's page (`ruff rule S608`, or the link in Ruff's
output) and read the flagged code. If it is a real problem, fix it. If it is a false positive,
choose one of these, narrowest first:

1. Rewrite the code so the rule no longer applies, when that is just as clear.
2. Add `# noqa: <RULE>` on that one line, with a comment saying why. Never a bare `# noqa`.
3. Add a baseline entry with a `reason`, when the right fix is known but belongs in a later
   change. Say in the reason what that fix is.

Do not add S rules to `ignore`, `per-file-ignores` or `extend-exclude` in `pyproject.toml`, and do
not narrow the scanned path: those hide every future finding of that kind, not just the reviewed
one. Each new baseline entry or `noqa` is reviewed in its pull request like any other code.

**Maintaining it.** When code with a baseline entry is fixed or rewritten, delete or update
the entry in the same pull request (the job tells you which). A Ruff upgrade from Dependabot
can add S rules or change what they flag; new findings then fail the job on that pull request,
which is the time to triage them.

### Gitleaks

Gitleaks looks for credentials (API keys, tokens, private keys) in git history, using its
built-in rules. It runs as the open-source CLI (MIT licence), downloaded from the project's
GitHub release, not through a third-party action or service. What it scans depends on the
event:

- **Pull requests:** the pull request's commits (`base..head`), so a secret added in one commit
  and removed in a later one is still found.
- **Pushes to `main`:** the pushed commits (`before..after`); the full history when the push
  has no usable "before" commit (a force push or a new branch).
- **Weekly and manual runs:** the full history of every branch and tag.

Secret values never leave the scanner: Gitleaks runs with `--redact`, the report script
refuses a report whose `Secret` or `Match` field is not redacted, and the summary shows only the
rule, file, line, commit and fingerprint (not the author or email either). No report is
uploaded as an artifact. Gitleaks prints only counts to the log.

The download is verified before it runs: the `linux_x64` tarball's SHA-256 must equal the
checksum pinned in `security.yml` and the one in the release's checksums file. Gitleaks does not
sign its releases, so the pinned checksum, reviewed when the version changes, is the trust
anchor.

Run it locally (Gitleaks [installed](https://github.com/gitleaks/gitleaks#installing), same
version as `GITLEAKS_VERSION` in `security.yml`):

```bash
gitleaks git --redact --ignore-gitleaks-allow .                         # all history
gitleaks git --redact --ignore-gitleaks-allow --log-opts="origin/main..HEAD" .  # your branch
gitleaks dir --redact .                                                  # working tree, uncommitted files too
```

**Investigating a finding.** Treat it as a real, leaked credential until shown otherwise: once
pushed, a secret is public on this repository, even if a later commit removes it.

1. Open the commit and line from the summary (the value is redacted there) and decide whether
   it is a credential.
2. If it is: revoke and rotate it with the provider first. Then remove it from the code, and
   read it from the environment instead (see the constitution's Technical Constraints).
   Rewriting history does not un-leak it; do that only on an unmerged branch.
3. If it is not (a test fixture, an example key, a hash): record it as a false positive.

**False positives** go in a `.gitleaksignore` file at the repository root, one fingerprint per
line as the summary shows it (`<commit>:<file>:<rule>:<line>`), with a comment above it saying
what it is. A fingerprint names one occurrence in one commit, so it cannot hide anything else.
Inline `gitleaks:allow` comments are not honoured (`--ignore-gitleaks-allow`), so every exception
is in that one reviewed file. Avoid a `.gitleaks.toml`: it can turn rules off for every file.
Because a pull request's scan uses the pull request's own copy of these files, the summary flags
any pull request that changes them as needing review.

#### Updating Gitleaks

Dependabot can't update the binary. To move to a new release:

1. Pick a release at least a week old (the same cooldown Dependabot uses) and read its notes.
2. Download `gitleaks_<version>_checksums.txt` from the release and take the line for
   `gitleaks_<version>_linux_x64.tar.gz`. Check it against a second download of the tarball
   (`sha256sum`).
3. Set `GITLEAKS_VERSION` and `GITLEAKS_SHA256` in `security.yml` together, and run the workflow
   by hand on the branch to see that history still scans clean (new rules can find old things).

### pip-audit

pip-audit checks every package pinned in `uv.lock` against the advisories in the PyPI JSON API
(the PyPA advisory database, also published through OSV). It covers the runtime dependencies,
the `gemini`, `vertex` and `hosted` extras and the `dev` group, direct and transitive. The report's
"optional (gemini)" label covers all three extras.

It audits the lock file as it is. The job exports `uv.lock` with
`uv export --locked --all-extras --all-groups --no-emit-project`, which fails rather than
re-resolve when the lock is stale, and checks that `uv.lock` and `pyproject.toml` are unchanged
afterwards. The export's environment markers are removed before the audit, so packages that only
install on some platforms (`colorama` on Windows, for example) are audited too. pip-audit then
checks those exact pins (`--disable-pip`, no resolution), and `--strict` makes any package it
cannot check a failure; the report script also fails the job if any exported package is
missing from the result. Each finding is labelled runtime, optional (gemini) or dev, from two
more exports. Nothing is upgraded: fixing a finding is a normal dependency change.

pip-audit itself is not in `uv.lock` (adding it would re-resolve the project's dependencies). It
is installed into its own virtual environment from
[`.github/security/pip-audit/requirements.txt`](../.github/security/pip-audit/requirements.txt),
which pins it and its dependencies with hashes, and which Dependabot keeps current.

Run it locally:

```bash
uv export --locked --all-extras --all-groups --no-emit-project --format requirements.txt \
  --quiet --output-file /tmp/all.txt
uv run --locked python scripts/security_report.py strip-markers /tmp/all.txt /tmp/audit.txt
uvx --with-requirements .github/security/pip-audit/requirements.txt pip-audit \
  --requirement /tmp/audit.txt --require-hashes --disable-pip --strict
```

**Limitations.**

- Only packages in `uv.lock` are audited. The build backend (`hatchling`, unpinned under
  `[build-system]`), uv, the Python interpreter, the runner's system libraries and the GitHub
  Actions are not.
- It knows only published advisories, in one database. A vulnerability with no advisory yet, or
  one only in the GitHub Advisory Database, is not reported (Dependabot alerts use that one).
- It reports whether a pinned version is affected, not whether this project calls the affected
  code.
- `co-scientist` itself is not audited (it is not on PyPI).

**Investigating a finding.** Read the advisory (the summary links each one) and check whether
the vulnerable code path is reachable here. Then upgrade the package in a normal pull request:
`uv lock --upgrade-package <name>` for a transitive dependency, or raise the floor in
`pyproject.toml` for a direct one, and run the checks. A Dependabot security update pull request
may already exist for it.

**False positives and accepted risk.** When there is no fix yet, or the advisory does not apply,
add `--ignore-vuln <ID>` to the `Audit dependencies` step in `security.yml`, one flag per
advisory, with a comment beside it saying why and when to look again. Remove it once a fix is
merged. Never ignore a whole package.

**Maintaining it.** Dependabot updates `requirements.txt` weekly. To change it by hand, edit
`requirements.in` and recompile from that directory with the command in the file's header:

```bash
cd .github/security/pip-audit
uv pip compile --generate-hashes --universal --python-version 3.12 requirements.in -o requirements.txt
```

### Overlap with GitHub's own security features

As of 2026-12-19 the repository (public) has these enabled in its settings:

| GitHub feature | Overlaps with | What the workflow adds | What only GitHub does |
| --- | --- | --- | --- |
| Secret scanning, with push protection (partner patterns only; non-provider patterns and validity checks are off) | Gitleaks | Generic and non-partner patterns, a result on the pull request itself, reproducible locally | Blocks a push before the secret lands; partner notification and revocation; alerts for issues and comments |
| Dependabot alerts and security updates | pip-audit | A check on the pull request that introduces a vulnerable pin; a second advisory source (PyPI/OSV) | GitHub Advisory Database; opens fix pull requests; alerts for the pinned Actions |
| Code scanning, CodeQL default setup (Python and Actions; on pull requests and weekly) | Ruff S | Fast pattern checks CodeQL does not make (`assert`, weak random, hard-coded passwords) | Data-flow analysis (injection, path traversal, SSRF); workflow injection checks |

The overlap is deliberate: each pair uses different rules or a different database, and the
workflow's results appear on the pull request even without access to the repository's Security
tab. When the two disagree, treat the stricter result as the one to resolve. Alerts from the
GitHub features are only visible on the Security tab.

## Other workflows

`claude.yml` (answers `@claude` mentions) and `claude-code-review.yml` (reviews each pull request)
run Claude Code and need a `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY` repository secret. They
are not required checks and are separate from `check`, which stays offline. `security.yml` is
described under [Security checks](#security-checks). Pull requests opened by
Dependabot don't receive repository secrets, so the review job is expected to fail on them; that
doesn't block merging, and `check` still runs normally.
`project-status.yml` keeps the project board current; see
[Project board status](#project-board-status). `release.yml` and `deploy.yml` are described under
[Releases](#releases).

## Releases

Merging to `main` deploys nothing. A release bundles every pull request merged since the last one,
gets a version, and is what runs on Google Cloud.

**Cut a release:** Actions → **Release** → Run workflow, on `main`, and choose which part of the
version to raise: `minor` for new features, `patch` for fixes only, `major` for a change that
breaks existing runs, configuration or the API. The first release is always `v0.1.0`. The workflow:

1. stops if `check` or `gitleaks` has not passed on the latest `main` commit, or if nothing has
   been merged since the last release;
2. tags that commit and publishes a GitHub Release. Its notes list the merged pull requests,
   grouped by label ([`.github/release.yml`](../.github/release.yml));
3. runs the **Deploy** workflow for the new tag, which waits for approval first if the
   `production` environment requires it.

**Retry or roll back:** Actions → **Deploy** → Run workflow, on `main`, with the tag of any
release. An image that was already built is reused, so going back skips the build. A release
that raised a stored record's schema version cannot be rolled back safely once it has written runs:
older code refuses newer records. Fix forward instead.

Deploying ([`deploy/gcp/rollout.sh`](../deploy/gcp/rollout.sh)) builds the image from the tag and
changes only the image of the API service and the worker job; the image's tag is the release
version. Run segments already executing finish on the old version and continue on the new one.
Settings, administrators, team access and changes to the deployment itself (memory, timeouts,
permissions) are not part of a release: apply those with `deploy.sh`, as before. It also builds
the current checkout, so run it from the live release's tag, then run Deploy for that tag to put
the release's image name back.

The Git tag is the release version. `version` in `pyproject.toml` is the Python package's own,
which is not published, and does not follow it.

### Setting up releases

Once per repository, after the first `deploy.sh`:

1. **Google Cloud.** As a project Owner, with `gcloud` signed in (Cloud Shell works):

   ```bash
   PROJECT=my-project deploy/gcp/github.sh "$(gh api repos/OWNER/NAME --jq .id)"
   ```

   This lets the deploy job, and only that job (this repository, on `main`, in the `production`
   environment), sign in as the `co-scientist-deployer` service account. No key is stored anywhere.
2. **Environment.** Repository Settings → Environments → New environment, named `production`.
   Under Deployment branches and tags allow only `main`. To approve each deployment, add yourself
   under Required reviewers; without a reviewer, a release deploys as soon as it is cut.
3. **Variables.** Settings → Secrets and variables → Actions → Variables: add `GCP_PROJECT`,
   `GCP_REGION` and `GCP_WORKLOAD_IDENTITY_PROVIDER` as repository variables, with the values the
   script printed. The Release workflow refuses to run until they are set.

The repository is public, so workflow logs, which name the Google Cloud project, are too.

## Project board status

[`.github/workflows/project-status.yml`](../.github/workflows/project-status.yml) moves this
repository's issues on the owner's GitHub Project (Projects v2) board, using the pull requests
that link them. [`scripts/project_status.py`](../scripts/project_status.py) holds the rules
(its docstring is the full list):

| Event | Linked issues move to |
| --- | --- |
| Spec pull request (changes only `specs/`) opened, edited, ready or back to draft | Specifying |
| Other pull request opened or converted as a draft | In progress |
| Other pull request opened or marked ready for review | In review |
| Other pull request merged | Verification (`Closes #N`), In progress (`Part of #N`) |
| Issue assigned, from no status or Ready | In progress |

- **Linking.** A pull request links an issue in its description with a closing keyword
  (`Closes #44`, `Fixes #44`, `Resolves #44`) or a reference keyword (`Part of #44`,
  `Refs #44`, `Related to #44`, `See also #44`), as the pull request template's **Related
  issue** line does. A bare `#44` does not link. When the description of an open pull request is
  edited, only the issues it newly links move; rewording a link (say `Closes` to `Part of`)
  moves nothing, so an edit does not undo a manual move. An issue that is not on the board yet
  is added.
- **Manual columns.** Ready (the spec is accepted) and Done (the issue is accepted) are never
  set by the workflow, and an issue in Done is never moved. A merged spec pull request, a pull
  request closed without merging, and closing an issue change nothing.
- **Not a required check.** A failed run never blocks a merge. Without `PROJECT_TOKEN` the job
  passes with a warning and changes nothing (as on fork and Dependabot pull requests).
- **Hardening.** It runs on `pull_request`, not `pull_request_target`, which GitHub blocks by
  default in public repositories since 2026-12-02. So a pull request runs its own copy of the
  workflow and script, with the token: anyone who can push a branch here can use it, which is
  why it has only the `project` scope. Pull requests from forks and from Dependabot get no
  secrets, so for them the job passes with a warning and changes nothing. The job checks out
  only `scripts/project_status.py` and reads the pull request's description from the event
  payload as data. The workflow token is read-only (`contents: read`); actions are pinned to full
  commit SHAs. Its only network access is the GitHub GraphQL API. `CODEOWNERS`
  covers the workflow and the script.

### Setting it up

1. **Create the token.** A classic personal access token
   (Settings → Developer settings → Personal access tokens → Tokens (classic) → Generate new
   token (classic)) with the **`project`** scope only, no expiry longer than you are willing to
   rotate. The repository is public, so no `repo` scope is needed to read its issues and pull
   requests. Fine-grained tokens are not documented to work with Projects owned by a user
   account; use one only if you have checked that it can read and write the board.
2. **Save it as a repository secret** named `PROJECT_TOKEN`: repository Settings → Secrets and
   variables → Actions → Secrets → New repository secret.
3. **Set the project number** as a repository variable named `PROJECT_NUMBER` (same page, the
   Variables tab): the `N` in `https://github.com/users/<owner>/projects/N`.
4. **Turn off the board's own Done workflows.** On the project, open ⋯ → Workflows and disable
   **Item closed** and **Pull request merged**. Both are on by default and set Done, which would
   skip Verification as soon as a `Closes #N` pull request merges. **Auto-add to project** can
   stay on, or off: the workflow adds the issues it moves.

Optional variables, all on the same Variables tab, for a board that differs from the defaults:
`PROJECT_OWNER` (default: the repository owner), `PROJECT_STATUS_FIELD` (default `Status`), and
the option names `PROJECT_STATUS_SPECIFYING`, `PROJECT_STATUS_READY`,
`PROJECT_STATUS_IN_PROGRESS`, `PROJECT_STATUS_IN_REVIEW`, `PROJECT_STATUS_VERIFICATION` and
`PROJECT_STATUS_DONE` (defaults `Specifying`, `Ready`, `In progress`, `In review`,
`Verification`, `Done`). Names match ignoring case and any emoji in front. If the board lacks
one of the four options the workflow sets, the run fails and its log lists the options it found.

To check the setup, open a draft pull request whose description says `Part of #N` for a test
issue, and read the **Update the project board** step's log in the Actions tab.
