# Expert evaluation protocol (SC-004)

SC-004 is the one success criterion the test suite cannot decide:

> In a blinded side-by-side review by domain experts on a fixed set of goals, the top ranked
> hypotheses are preferred over single-shot model answers to the same goal in a majority of
> comparisons.

Every other criterion is a property of the records a run writes, so it is checked by tests and by
[quickstart.md](../specs/001-hypothesis-engine/quickstart.md). This one is a claim about whether
the loop produces better science, and only domain experts can answer it. This document is the
protocol for asking them, written to be pre-registered: fix it, including the analysis, before any
hypothesis is generated, so that the result cannot be chosen after the fact.

## What is compared

Each comparison is one research goal, one hypothesis from the system, and one single-shot answer:

- **System side**: a top-ranked hypothesis from a completed run on that goal, taken in rank order
  (rank 1, then 2, then 3) so that the selection rule is fixed in advance.
- **Baseline side**: one call to the same model profile the Generation agent used, with the same
  effort and token settings, given the same goal and constraints, asked for its single best
  hypothesis. No tournament, no reviews, no evolution.

The baseline is deliberately the same model, not a weaker one. The question is what the multi-agent
loop adds, not which model is better. A baseline on a different model answers a different question
and must not be substituted quietly.

## Goals

- At least 10 goals, fixed before the first run and listed in the round's `goals.md`.
- Each goal must be one the reviewers can judge: within their field, open rather than settled, and
  answerable by a mechanistic hypothesis.
- Goals that the safety screen refuses are excluded, and the refusal is recorded instead.
- No goal may be chosen because a pilot run on it looked good. If a pilot is run, say so and draw
  the evaluation goals from a set fixed before the pilot.

## Reviewers

- At least three domain experts per goal, reviewing independently, with no sight of each other's
  answers.
- Nobody who built, configured, tuned or ran the system reviews its output.
- Each reviewer declares conflicts of interest before being assigned goals.
- Reviewers are told that both hypotheses are unverified and machine-generated, and that either
  side may be either option. They are not told which side is which, how many of each there are, or
  anything about how the system works.

## Blinding

The reviewers see two hypotheses, A and B. Everything that could reveal the source is removed
before the packet is written:

- Provenance: the producing agent, the model, the method, lineage, prompt versions, run and
  hypothesis ids.
- Tournament artefacts: Elo ratings, match counts, reviews, scores, cluster labels, and the
  system's own section headings.
- Citations and source lists, which only the system side has.
- The "Unverified hypothesis" banner, which is printed once over both sides instead.

The order of A and B is randomised per comparison from a recorded seed, and the assignment is kept
in a key file the reviewers never receive.

Length and register are the usual leak. Before a round, check that the two sides have comparable
length distributions; if they do not, bring the baseline prompt's requested shape into line with
the system's (hypothesis, reasoning, experiment) rather than editing either side's text.

## Building the materials

```bash
# One completed run per goal, with the configuration the evaluation is about.
uv run co-scientist goal new "<goal text>" --constraint "<constraint>"
uv run co-scientist run plan <goal-id> --budget-cost 20 --max-iterations 4
uv run co-scientist run start <run-id> --follow

# Blinded packets plus the key, for every run in the round.
uv run python scripts/evaluation_materials.py \
  --workspace ./ws --out ./evaluation/round-1 \
  --run <run-id> --run <run-id> --top 3 --seed 1
```

`evaluation/round-1/packets/` is what the reviewers get. `evaluation/round-1/key.json` holds the
A/B assignment and must stay out of that folder when it is sent.

Record alongside the packets: the configuration file, the model profiles and versions, the run
ids, the token and cost usage, and the date. A later round on different models is a different
measurement and must be reported separately.

## Comparing runs with and without literature search

A second comparison asks what searching for sources does to the hypotheses. It is not SC-004:
both sides come from the system, and only literature search differs. The switch covers generation,
full and deep reviews and evidence-strengthening evolution together, so the result does not show
which of them made the difference.

```bash
uv run co-scientist run plan <goal-id> --budget-cost 4 --max-iterations 1
uv run co-scientist run plan <goal-id> --budget-cost 4 --max-iterations 1 --no-literature
# Planning writes criteria for each run: give the second run the first one's.
uv run co-scientist run edit <search-off-run-id> --criterion "<criterion>" --criterion "<criterion>"
uv run co-scientist run start <search-on-run-id> --seed 1
uv run co-scientist run start <search-off-run-id> --seed 1
```

**Automated comparison.** Two runs with the same settings also differ by chance, so plan at least two
runs with search and two without per goal, all with the same criteria and different `--seed` values
within a setting, and compare them all:

```bash
uv run python scripts/compare_runs.py --workspace ./ws --out ./evaluation/sources-1 \
  --run <on-1> --run <on-2> --run <off-1> --run <off-2> --judge <model-profile>
```

It reports how alike runs with the same setting are, how alike runs with different settings are, the
gap between the two, and the probability of a gap at least that large by chance. `--judge` names the
model that compares ideas and costs one call per ordered pair of runs; without it only wording is
compared, at no cost. With two runs of each setting, one goal can never give a probability below
1/3, and three goals are the fewest that can reach 0.05. A gap shows that sources change the
hypotheses, not that they improve them.

**Blinded comparison by people.** This asks which side is better:

```bash
uv run python scripts/evaluation_materials.py \
  --workspace ./ws --out ./evaluation/sources-1 \
  --pair <search-on-run-id> <search-off-run-id> --top 3 --seed 1
```

`--pair` matches system-written hypotheses by rank and removes source ids, web addresses and DOIs.
It refuses runs that differ in anything but literature search, did not complete, stopped on their
budget, or (with search on) cited nothing. Author names in prose can remain, so also ask reviewers
which side they think used sources, and report how often they were right.

## What each reviewer answers

For every comparison, in this order:

1. **Forced choice (the primary endpoint)**: "Which hypothesis would you rather spend a month of
   lab time testing?" A, B, or no preference. The question is about research value, not writing
   quality.
2. **Per-criterion ratings**, each 1 to 5, for both A and B: novelty, mechanistic plausibility,
   testability with the stated experiment, and usefulness for the stated goal.
3. **One sentence** on what decided the choice.

Ratings are secondary. The forced choice is the endpoint SC-004 names, and reporting a different
measure as if it were the criterion is how an evaluation becomes marketing.

## Analysis, fixed in advance

- **Endpoint**: the proportion of comparisons in which the system side is preferred, counting only
  comparisons where a preference was expressed.
- **Decision rule**: SC-004 is met when that proportion is above 0.5 and a two-sided exact binomial
  test rejects 0.5 at α = 0.05. With 10 goals × 3 ranks × 3 reviewers = 90 comparisons, 55 of 90
  preferences are needed to reject, which gives 81% power against a true rate of 0.65 and 46%
  against 0.60. At 60 comparisons the same test has 56% power against 0.65, so a round that small
  is reported as underpowered rather than as a result. These figures treat the comparisons as
  independent, which they are not, so read them as the best case.
- **Clustering**: comparisons are not independent, since each reviewer sees several and each goal
  appears several times. Report the headline proportion with a confidence interval from a bootstrap
  resampled by goal, and say so when it is wider than the naive interval.
- **"No preference"** is reported as its own number and excluded from the test. A round where it
  exceeds a third of comparisons says the goals or the materials did not separate the two sides.
- **Agreement**: report Fleiss' kappa across reviewers for the forced choice. It is reported, not
  gated: low agreement on hypotheses is informative, not a failure of the protocol.
- **No subgroup rescue**: if the overall result fails, a subset that passes (one field, one rank,
  one reviewer) is exploratory and must be labelled that way.

## Reporting

A round is reported in `evaluation/round-N/results.md` with: the goals, the configuration, the
number of comparisons, the preference proportion with its interval and the test result, the
per-criterion means, the "no preference" rate, the agreement statistic, and the raw responses.
Pre-registered deviations are listed with their reasons.

A failed round is published in the same place as a passing one.

## Limits of this protocol

- It measures preference between two hypotheses, not whether either is true. Only experiments
  decide that, and nothing here should be read as validation.
- Rank-1 hypotheses are chosen by the tournament, so the evaluation measures the loop and the
  ranking together. It cannot say which of the two did the work; that needs an ablation, with the
  tournament replaced by random selection from the same pool.
- Reviewer expertise varies, and three reviewers per goal is enough to detect a large effect and
  not a small one.
- The result is specific to the models, the literature source and the budget used. It does not
  carry over to an on-premises configuration without running the round again there.
