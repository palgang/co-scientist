# Contract: `co-scientist` CLI

All commands take `--workspace PATH` (default `./.co-scientist`, holding the SQLite database) and
`--json` to print machine-readable output. Exit codes: 0 success, 1 user error, 2 refused by safety
screen, 3 budget too small, 4 internal error.

| Command | Purpose | Key options | Output |
|---|---|---|---|
| `co-scientist goal new "<text>"` | Create a goal and screen it | `--constraint`, `--preference`, `--attach FILE` (repeatable) | Goal id, safety verdict |
| `co-scientist run plan <goal-id>` | Draft a run configuration for review | `--budget-time`, `--budget-tokens`, `--budget-cost`, `--max-iterations`, `--concurrency` | Run id (status `draft`) and the configuration |
| `co-scientist run edit <run-id>` | Edit a draft configuration | `--criterion`, budget options | Updated configuration |
| `co-scientist run start <run-id>` | Start or resume a run | `--follow` to stream status | Final status and stop reason |
| `co-scientist run pause <run-id>` | Pause after in-flight tasks finish | | Status |
| `co-scientist status <run-id>` | Live status | `--top N` (default 10) | Leaderboard, budget used/left, tasks per agent and state |
| `co-scientist hypotheses list <run-id>` | Ranked list | `--all` to include rejected/withheld | id, rank, Elo, summary, status |
| `co-scientist hypotheses show <hyp-id>` | Full detail | | Text, reviews, matches, Elo history, cluster, lineage, sources |
| `co-scientist hypotheses add <run-id>` | Scientist hypothesis | `--summary`, `--rationale`, `--experiment` or `--file` | Hypothesis id |
| `co-scientist review add <hyp-id>` | Scientist review | `--verdict`, `--critique`, `--score crit=N` | Review id |
| `co-scientist hypotheses mark <hyp-id>` | Preference | `--preferred` or `--rejected` | Status |
| `co-scientist export <run-id>` | Export results | `--format md\|json`, `--out PATH` | File path |

JSON output shapes mirror the records in [data-model.md](../data-model.md).
