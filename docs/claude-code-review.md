# Claude Code reviews on GitHub

Two workflows run [Claude Code](https://github.com/anthropics/claude-code-action) on this repository:

| Workflow | Runs when | What it does |
|---|---|---|
| `.github/workflows/claude-code-review.yml` | A non-draft PR is opened, reopened, marked ready, or gets new commits | Reviews the diff, leaves inline comments on specific lines and one summary comment |
| `.github/workflows/claude.yml` | Someone writes `@claude` in a PR or issue comment, review, or new issue | Does what was asked, e.g. `@claude review this PR again` or `@claude fix the mypy error` |

## One-time setup

1. Install the Claude GitHub App on this repository: https://github.com/apps/claude
2. Add **one** repository secret under *Settings > Secrets and variables > Actions*:
   - `CLAUDE_CODE_OAUTH_TOKEN`: run `claude setup-token` locally to bill your Claude Pro/Max plan, or
   - `ANTHROPIC_API_KEY`: an API key from https://console.anthropic.com (billed per use).

The workflows only run once they are on `main`: the action checks that the workflow file matches the
default branch, so the PR that adds them is not reviewed by them.

## Tuning

- Change what the reviewer looks for in the `prompt` of `claude-code-review.yml`.
- Pick a model by adding `--model <id>` to `claude_args`.
- To review only on request, delete `claude-code-review.yml` and use `@claude review this PR`.
