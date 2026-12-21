# Research: Research Overview on the Run Page

## R1. Where the page gets the overview

- **Decision**: a new read-only endpoint, `GET /api/runs/{id}/overview`, returning
  `{overview, feedback}`.
- **Rationale**: `GET /api/runs/{id}` is documented as `{meta, status}` with `status` equal to the
  CLI's `status --json`; adding prose there would break that equivalence and the contract test
  that checks it. A separate endpoint keeps each response's meaning fixed and can be fetched
  together with the hypothesis list, which the run view already loads on every refresh.
- **Alternatives considered**: a field on `GET /api/runs/{id}` (breaks the stated equivalence);
  parsing the Markdown export in the browser (fragile, downloads everything on every poll).

## R2. Keeping withheld content out

- **Decision**: move the export's meta-review filter (drop meta-reviews older than the latest
  withholding, including a pending unsafe review, and remove withheld ids from directions) into
  `export.visible_meta_reviews(memory, run_id)`, used by both `export.collect` and the endpoint.
- **Rationale**: FR-005 requires the page to show exactly what the export would. One function
  means one rule; the existing export regression tests keep covering it.
- **Alternatives considered**: calling `export.collect` from the endpoint (also reads matches,
  sources and model calls on every poll); a second copy of the rule (drifts).

## R3. Which records are "latest"

- **Decision**: the overview is the last overview in stored order, as `export.collect` picks it;
  the feedback is the one with the highest iteration, ties broken by creation time.
- **Rationale**: matches the export for the overview (SC-002); feedback is per iteration, so the
  highest iteration is the latest the run has reached.

## R4. The message when there is no overview

- **Decision**: decided in the browser from the run's hosted state: queued, running,
  between segments, paused or stopped say it "will be written when the run finishes"; completed
  or failed say the run "finished without a research overview". No section before planning or
  for a refused run (the page already explains those).
- **Rationale**: the state is already on the page; paused and stopped runs can be resumed and
  finish later.

## R5. Showing prose

- **Decision**: text nodes only (as everywhere in the UI), with `white-space: pre-wrap` so the
  model's paragraphs and lists keep their line breaks without interpreting Markdown.
- **Alternatives considered**: a Markdown renderer (a dependency and an injection surface for
  model output).
