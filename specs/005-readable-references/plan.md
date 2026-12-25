# Implementation Plan: Readable Research Directions and Source References

**Branch**: `claude/project-thread-i0yc5u` | **Date**: 2026-12-20 | **Spec**: [spec.md](./spec.md)

## Summary

Presentation-only fix for issue #40. A shared Python helper finds well-formed source ids in text and
renders them against the run's retrieved sources: as Markdown links in the export, as "title (URL)"
in `hypotheses show`, and as "unavailable source" when unknown. The web UI does the same in
`render.js`, building link nodes (never markup) from a new read-only endpoint,
`GET /api/runs/{id}/sources`, that lists every source retrieved during the run. Clusters with an
empty label are shown as "Unlabelled direction N". No stored record, prompt or agent changes.

## Technical Context

**Language/Version**: Python 3.12; JavaScript ES2022 modules (UI, no build step)

**Primary Dependencies**: none new (standard-library `re`; FastAPI already present)

**Storage**: SQLite workspace, read only; no schema change

**Testing**: pytest (export, CLI, API contract), `node --test` for `render.js`

**Target Platform**: CLI, hosted API on Cloud Run, desktop browsers

**Performance Goals**: one extra small request per UI view load (id, title, URL per source)

**Constraints**: offline deterministic tests; text stays text in the UI; JSON outputs unchanged

**Scale/Scope**: runs with up to a few hundred sources

## Constitution Check

| Principle | How the plan complies | Status |
|---|---|---|
| I. Scientist in the loop | No change to steering. | Pass |
| II. Grounded and traceable | Inline references become followable links to retrieved sources; unretrieved ids are shown as "unavailable source", never as links; stored records unchanged. | Pass |
| III. Safety | No change to screening; the sources endpoint lists only literature records, behind the same identity check. | Pass |
| IV. Modularity | Presentation helpers only; no agent contract changes. The API addition is read-only and documented. | Pass |
| V. Test-first | Failing tests for each surface before code. | Pass |
| VI. Observable, budgeted | No model calls, no cost. | Pass |
| VII. Simplicity | One helper module, one read-only endpoint; no new dependency. | Pass |
| Technical constraints | No schema change, no secrets, no new network access. | Pass |

Sensitive changes: none of the listed kinds. The new endpoint exposes records already visible to
every member through hypothesis details and exports.

## Design

- `src/co_scientist/references.py`: `SOURCE_ID` pattern, `source_ids_in(text)`,
  `link_references(text, sources, names, style)` with `markdown` and `plain` styles, `truncate(text, n)` that
  never splits an id, `direction_label(label, position)`, `UNAVAILABLE_SOURCE`.
- `export.to_markdown`: apply `link_references` to titles, summaries, rationale, experiment, review
  critiques (after id-safe truncation), research overview and directions; `_citation` shows
  "unavailable source" for an unknown well-formed id.
- `cli.hypotheses show`: apply the plain style to text fields and review critiques, resolving
  against the run's sources.
- `hosted/api.py`: `GET /api/runs/{id}/sources` → `[{id, title, url}]` (see
  [contracts/api.md](./contracts/api.md)).
- UI: `api.sources(id)`; `render.js` gets `sourceText(text, refs)` (nodes with links) and
  `plainSources(text, refs)` (string), and `directionName(cluster, index)`; views take a `sources`
  list. `app.js` loads sources with the run, tournament and hypothesis views.

### Hypothesis mentions (US4, added 2026-12-25)

The same substitution also covers `hyp_` ids. `references.link_references` (formerly `link_sources`)
takes the names of the hypotheses that may be shown, built by `references.hypothesis_names`; the
export passes its visible hypotheses and the CLI those not withheld. In `render.js` one map holds
both kinds of reference, and hypotheses come from the rows the views already load; the tournament
view now loads all visible hypotheses, not only ranked ones, so that debates resolve. No API, prompt,
record or schema change; the Constitution Check above is unaffected.

## Project Structure

```text
specs/005-readable-references/   spec.md, plan.md, tasks.md, contracts/api.md, checklists/
src/co_scientist/references.py   new
src/co_scientist/export.py       Markdown export
src/co_scientist/cli.py          hypotheses show
src/co_scientist/hosted/api.py   sources endpoint
src/co_scientist/hosted/ui/      api.js, render.js, app.js
tests/unit/test_references.py    new: helper, export, CLI
tests/contract/                  API sources endpoint
tests/ui/js/render.test.mjs      UI substitution and fallback
```

## Complexity Tracking

None.
