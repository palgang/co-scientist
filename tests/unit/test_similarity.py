"""The Proximity agent's similarity backends, and which one a configuration gets."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest
from pydantic import ValidationError

from co_scientist.models.base import AgentName
from co_scientist.models.hypothesis import Hypothesis, Provenance
from co_scientist.providers.base import ProviderError
from co_scientist.providers.registry import InvalidOutputError
from co_scientist.similarity import (
    MAX_JUDGED_POOL,
    ModelJudgedSimilarity,
    PairScore,
    PairScores,
    TfidfSimilarity,
    cluster_from_similarities,
)


def hypotheses(n: int) -> list[Hypothesis]:
    return [
        Hypothesis(
            run_id="run_1",
            title=f"H{i}",
            summary=f"Summary {i}",
            rationale=f"Why {i}",
            provenance=Provenance(agent=AgentName.GENERATION, method="debate"),
        )
        for i in range(n)
    ]


@dataclass
class FakeResult:
    value: PairScores


@dataclass
class FakeCaller:
    """Stands in for the Proximity agent's recorded `AgentLLM`."""

    scores: list[PairScore] | None = None
    raises: Exception | None = None
    prompts: list[str] = field(default_factory=list)

    async def structured(self, system: str, user: str, schema: type[Any]) -> FakeResult:
        self.prompts.append(system)
        if self.raises is not None:
            raise self.raises
        return FakeResult(PairScores(scores=list(self.scores or [])))


async def test_the_model_scores_every_pair_in_one_call() -> None:
    """One call per clustering, not one per pair: the cost must not grow with the pool."""
    caller = FakeCaller(
        scores=[
            PairScore(pair=0, score=0.9),
            PairScore(pair=1, score=0.1),
            PairScore(pair=2, score=0.2),
        ]
    )
    backend = ModelJudgedSimilarity(caller, "Explain X")

    matrix = await backend.similarities(hypotheses(3))

    assert len(caller.prompts) == 1
    assert backend.name == "model-judged"
    assert matrix == [[1.0, 0.9, 0.1], [0.9, 1.0, 0.2], [0.1, 0.2, 1.0]]
    # The scores go through the same clustering as every other backend.
    groups, duplicates = cluster_from_similarities(hypotheses(3), matrix)
    assert [sorted(g) for g in groups] == [[0, 1], [2]]
    assert duplicates == [(0, 1)]


async def test_the_goal_and_both_hypotheses_reach_the_prompt() -> None:
    caller = FakeCaller(scores=[PairScore(pair=0, score=0.5)])
    await ModelJudgedSimilarity(caller, "Explain nutrient uptake").similarities(hypotheses(2))

    prompt = caller.prompts[0]
    assert "Explain nutrient uptake" in prompt
    assert "[0] H0" in prompt and "[1] H1" in prompt
    assert "0: [0] vs [1]" in prompt


async def test_an_empty_pool_asks_the_model_nothing() -> None:
    caller = FakeCaller(scores=[])
    assert await ModelJudgedSimilarity(caller, "g").similarities([]) == []
    assert caller.prompts == []


async def test_a_pool_too_large_to_judge_hands_over_to_the_fallback() -> None:
    """Every pair is judged, so the prompt grows with the square of the pool."""
    caller = FakeCaller(scores=[])
    backend = ModelJudgedSimilarity(caller, "g")

    matrix = await backend.similarities(hypotheses(MAX_JUDGED_POOL + 1))

    assert caller.prompts == []
    assert backend.name == TfidfSimilarity.name
    assert len(matrix) == MAX_JUDGED_POOL + 1
    assert any("more than the" in note for note in backend.notes)


@pytest.mark.parametrize(
    "failure", [InvalidOutputError("not json"), ProviderError("the endpoint is down")]
)
async def test_a_model_failure_falls_back_instead_of_taking_the_run_down(
    failure: Exception,
) -> None:
    """Clustering is on the path of every iteration; it must not be a single point of failure."""
    backend = ModelJudgedSimilarity(FakeCaller(raises=failure), "g")

    matrix = await backend.similarities(hypotheses(3))

    assert backend.name == TfidfSimilarity.name
    assert len(matrix) == 3 and matrix[0][0] == 1.0
    assert backend.notes and str(failure) in backend.notes[0]


async def test_a_partly_scored_answer_falls_back_rather_than_reading_as_unrelated() -> None:
    """A missing pair would silently score 0.0, which lets a near-duplicate through."""
    caller = FakeCaller(scores=[PairScore(pair=0, score=0.95)])  # pairs 1 and 2 unscored
    backend = ModelJudgedSimilarity(caller, "g")

    await backend.similarities(hypotheses(3))

    assert backend.name == TfidfSimilarity.name
    assert "2 of 3 pairs were not scored" in backend.notes[0]


async def test_a_score_outside_the_range_is_a_failed_answer() -> None:
    """The schema bounds the scores, so a model that invents 7.0 does not skew the clustering."""
    with pytest.raises(ValidationError):
        PairScores(scores=[PairScore(pair=0, score=7.0)])
