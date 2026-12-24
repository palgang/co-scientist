# Implementation Plan: Runs Without Literature Search

**Branch**: `claude/project-thread-ue15w3` | **Date**: 2026-12-22 | **Spec**: [spec.md](./spec.md)

## Summary

`run plan --no-literature` stores the existing `none` literature source in the run's configuration,
so planning, resuming and tool selection need no new state. Agents that would search choose a
search-off prompt when their plan has no literature; the search-on prompts are not edited.
`evaluation_materials.py` gains `--pair` for a blinded comparison of two runs, and
`compare_runs.py` compares repeated runs automatically.

## Technical Context

**Language/Version**: Python 3.12

**Primary Dependencies**: none new

**Storage**: SQLite workspace; no new field, no schema change

**Testing**: pytest with fake providers and the scripted model; no network

**Target Platform**: CLI; hosted runs whose configuration has no literature source also get the
search-off prompts

**Constraints**: search-on prompts byte-identical (FR-006); offline, deterministic tests

## Constitution Check

| Principle | How the plan complies | Status |
|---|---|---|
| I. Scientist in the loop | The scientist chooses the option per run; the default is unchanged. | Pass |
| II. Grounded and traceable | Search-off runs cite nothing, prompts forbid naming publications, reviews list what needs a source, and the prompt version records the mode. | Pass |
| III. Safety | Goal and hypothesis screening unchanged; search-off reviews keep the `unsafe` verdict and safety score. | Pass |
| IV. Modularity | Uses the existing literature mode in each agent's plan; new prompts are versioned files. | Pass |
| V. Test-first | Failing tests before code for the option, the prompts and the pairing. | Pass |
| VI. Observable, budgeted | Budget, cost and call logging unchanged; the stored configuration shows the mode. | Pass |
| VII. Simplicity | Reuses the `none` source; no new setting, service or dependency. | Pass |
| Technical constraints | No migration, secret or new network access. | Pass |

Sensitive changes (CLAUDE.md): none of the listed kinds. Reviews are prompted differently when search
is off, which does not touch the safety screen.

## Design

- `models/run.py`: `LiteratureSettings.off()` returns a copy with search, fallback and DOI checks off.
- `cli.py`: `run plan --no-literature` applies it to the run's copy of the configuration.
- `agents/base.py`: `AgentContext.searches` is false when the plan's literature mode is `none`.
- `agents/generation.py`, `reflection.py`, `evolution.py`: pick the `_off` prompt when it is false.
  Reflection then uses the review schema without `evidence_strength`; Evolution uses a search-off
  instruction for its grounding strategy.
- `scripts/evaluation_materials.py`: `--pair`, checks and text cleaning.
- `scripts/compare_runs.py`: reuses those checks and the cleaning, `TfidfSimilarity` for wording and
  one structured call per ordered pair of runs for ideas (`prompts/run_overlap.md`). The probability
  is exact: each goal's relabelled gaps are enumerated and combined across goals.

**Alternatives rejected**: editing the shared prompts with a conditional section (changes the
search-on prompt versions, against FR-006); a separate switch per agent (not needed for the question,
and each extra arm adds paid runs).

## Complexity Tracking

None.
