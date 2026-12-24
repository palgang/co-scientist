# Contract: search-off runs and paired packets

Extends [001 contracts/cli.md](../../001-hypothesis-engine/contracts/cli.md).

## `co-scientist run plan <goal-id> --no-literature`

Plans the run with `literature_source` set to `source = "none"`, `fallback = "none"` and
`verify_dois = false`. Other literature settings are kept but unused. Without the option the
workspace configuration applies as before. The setting is part of the run's stored configuration, so
`run start` keeps it on resume. The agent table shows `none` under `literature` for every agent.

## `scripts/evaluation_materials.py --pair SEARCH_ON SEARCH_OFF`

Repeatable, and an alternative to `--run`; exactly one of the two is required. It makes no model
call. `--top` and `--seed` work as with `--run`. In `key.json` each entry has `packet`, `goal`,
`rank`, `A` and `B` (`search_on` or `search_off`), `A_hypothesis_id`, `B_hypothesis_id`,
`search_on_run` and `search_off_run`.

If any pair fails the checks in FR-008, the script prints every reason, writes nothing and exits 1.

When a pair has fewer than `--top` ranks, the script says how many it used.

## `scripts/compare_runs.py --run RUN ... --out DIR`

| Option | Meaning |
|---|---|
| `--run RUN` | A completed run; repeat for every run. Goal and setting are read from the run |
| `--judge PROFILE` | Model profile that compares ideas. Without it only wording is compared, at no cost |
| `--top N` | Most hypotheses taken per run (default 10) |
| `--material N` | Gap, in points, that counts as material (default 10) |

Writes `comparison.json` and `comparison.md`. A gap is the mean similarity of same-setting runs minus
that of different-setting runs, averaged over goals. Refusals print every reason, write nothing and
exit 1; so does a judging failure.

## Prompts

| Prompt | Search on | Search off |
|---|---|---|
| Generation, literature exploration | `generation_literature@1` | `generation_literature_off@1` |
| Generation, debate | `generation_debate@1` | `generation_debate@1` |
| Full review | `reflection_full@2` | `reflection_full_off@1` |
| Deep review | `reflection_deep@2` | `reflection_deep_off@1` |
| Evolution, grounding | `evolution_improve@2` | `evolution_improve_off@1` |
| Evolution, other strategies | unchanged | unchanged |

`run_overlap@1` is used only by `scripts/compare_runs.py`.
