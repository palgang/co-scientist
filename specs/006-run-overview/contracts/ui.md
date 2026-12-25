# Contract: run view, research overview section

Changes the **Run** row of [004 contracts/ui.md](../../004-web-ui/contracts/ui.md):

| View | Hash | API calls added | Shows |
|---|---|---|---|
| Run | `#/runs/{id}` | `GET /api/runs/{id}/overview` with the hypothesis list, on every load and poll once planned | a "Research overview" section (`h2`) before "Progress" |

Section contents, for a planned run:

1. With an overview: its text, then for each direction an `h3` with its title, its summary, a list
   of its hypotheses (each a link to `#/runs/{id}/h/{hid}` named by title, else summary, else id,
   followed by the unverified label), and "Suggested next experiments" as a list. Empty parts
   are omitted.
2. Without an overview: "The research overview will be written when the run finishes." for
   queued, running, between segments, paused and stopped runs; "This run finished without a
   research overview." for completed and failed runs.
3. With feedback: an `h3` "Latest meta-review feedback (iteration N)" and its text.

Layout (FR-010): where two columns of at least 24rem fit, the overview text and the feedback flow in
two columns, and each direction shows its summary on the left and its hypotheses and next
experiments on the right; a part without a neighbour takes the whole width. Otherwise everything
stacks in one column, in the order above.

All text is shown as text, with line breaks kept; source and hypothesis ids in it are shown by title and linked, as
[specs/005](../../005-readable-references/contracts/api.md) does elsewhere. No section before planning or for a refused
run.
