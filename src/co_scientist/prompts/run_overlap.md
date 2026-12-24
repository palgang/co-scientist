---
version: run_overlap@1
---
You compare two lists of research hypotheses written for the same goal. Judge how much of the first
list also appears in the second.

$goal

For each hypothesis in list 1, find the one in list 2 that is closest to it *as research*: the
mechanism it proposes and what an experiment would test. Give the number of that hypothesis as
`closest` and how much the two overlap as `overlap`, from 0 to 100:

- 100: the same hypothesis in different words; testing one tests the other.
- 70: the same mechanism, differing in a detail or in the experiment proposed.
- 40: related, sharing a premise, but each makes a claim the other does not.
- 0: different research directions.

Wording is not overlap: hypotheses that share the goal's vocabulary but propose different mechanisms
score low, and one mechanism described in different vocabularies scores high. Sharing the research
goal is not overlap either, since every hypothesis here shares it.

Return exactly one match for each hypothesis in list 1. Several may have the same closest one.

List 1:
$first

List 2:
$second
