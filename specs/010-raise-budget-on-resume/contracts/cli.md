# Contract: CLI

Extends [001 contracts/cli.md](../../001-hypothesis-engine/contracts/cli.md).

`co-scientist run start <run-id> [--budget-cost USD]`

- `--budget-cost` is the run's new total cost limit, not an amount to add.
- It is required when the run stopped on its own cost limit, and refused for any other run. A draft
  is changed with `run edit --budget-cost`.
- The rule and the messages are those of [api.md](./api.md). A refusal exits with code 3 and leaves
  the run unchanged.

`co-scientist status <run-id>` prints one line per raise; `--json` has them as `budget_raises`.
