# Research: Raise the cost limit when resuming a run

## R1. How to tell that a run stopped on its own cost limit

**Decision**: from the workspace run: status `stopped`, stop reason `budget`, an own cost limit
exists, the limit the supervisor used was not lower than it, and neither time nor tokens are used
up. If the run has a token limit and its cost limit is not fully used, a new limit is offered but
not required.

**Rationale**: these facts are already stored, so runs stopped before this feature qualify. Most
runs stop slightly below the limit, because the next task plus the closing reserve would not fit;
comparing spend with the limit alone would miss them. The worker lowers the run's own limit to the
team's remainder in the workspace only, so comparing it with `RunMeta.budget` tells the two apart.

**Alternatives considered**: a new "which limit" field on the run (unknown for existing runs, and
the previous release would refuse to read the record); parsing the status message (fragile).

## R2. Where the raise is stored

**Decision**: a separate record kind, `budget_raise`, in the workspace, and a list on `RunMeta`.

**Rationale**: `Run` refuses unknown fields, so a new field on it would make workspaces unreadable
for the previous release and block a rollback. An unknown kind is ignored, and `RunMeta` ignores
unknown fields. `RunMeta` needs the list so that the raise and the new limit are one atomic write
and are visible before a worker starts.

**Alternatives considered**: only the audit log (not readable by members, not in the CLI); a field
on `Run` (rollback).

## R3. When to write the closing summaries again

**Decision**: feedback and overview for the current iteration count as done unless a raise is newer
than the latest of them and a review or match is newer than that raise.

**Rationale**: they are written once per iteration, so a run that stops twice in one iteration
would keep an overview that ignores the work the scientist just paid for. Requiring new results
avoids paying for an identical overview when nothing fitted. Without a raise nothing changes.

**Alternatives considered**: deleting the old summaries on a raise (loses history, and leaves no
overview while the run works); starting a new iteration on a raise (changes the iteration limit).

## R4. API and CLI shape

**Decision**: optional body `{"max_cost_usd": 10}` on the existing resume endpoint; `run start
--budget-cost 10`, the name `run plan` and `run edit` already use for the absolute limit.

**Rationale**: one step for one intent, and existing clients that send no body keep working. The
issue suggested `--add-budget`, which would read as an increment.

## R5. Refusing instead of stopping at once

**Decision**: resuming a cost-stopped run without a new limit is refused.

**Rationale**: the issue asks for an empty entry to be refused, and the accepted request did no
work. It is a behaviour change for API and CLI users, so it is in the README and the PR.
