# Security policy

## Reporting a vulnerability

Please report security problems privately, not in a public issue, pull request or discussion.

1. Open the repository's [Security tab](https://github.com/palgang/co-scientist/security).
2. Choose **Report a vulnerability**.
3. Describe the problem, the affected version or commit, how to reproduce it, and the impact
   you expect.

Only the maintainer sees the report. The maintainer will reply in the report, work on a fix
there (in a private fork when code changes are needed), and publish a GitHub security advisory
once a fix is released, crediting you unless you ask not to be credited. This is a personal
research project maintained in spare time, so there is no guaranteed response time, but
reports are taken seriously.

Please do not test against other people's deployments or data, and give a reasonable time for
a fix before disclosing publicly.

## Supported versions

Only the latest commit on `main` is supported. There are no maintained release branches.

## Scope

Examples of what to report:

- API keys or other credentials that end up in logs, run records, exports or test recordings.
- Ways to get past the safety screening of research goals or generated hypotheses
  (see Principle III of the [constitution](.specify/memory/constitution.md)).
- Untrusted input (model output, literature sources, imported files) that can make the tool read
  or write files, run commands or reach hosts it should not.
- Ways to exceed a run's configured budget without the supervisor stopping it.
- Weaknesses in the CI and security workflows under `.github/`.

Not security issues, and welcome as normal issues:

- Hypotheses that are wrong, unoriginal or poorly grounded.
- A known vulnerability in a dependency that already has a public advisory. Dependabot and the
  `pip-audit` job track these (see [`docs/development.md`](docs/development.md#security-checks)).
