"""Agent input/output contracts for US1 (contracts/agents.md)."""

from __future__ import annotations

import pytest

from co_scientist.agents.base import AgentContext
from co_scientist.agents.generation import GenerationAgent
from co_scientist.agents.ranking import RankingAgent
from co_scientist.agents.reflection import ReflectionAgent
from co_scientist.literature import SourceCollector
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus, Provenance
from co_scientist.models.model_config import ModelProfile, ModelSettings
from co_scientist.models.review import Review, Reviewer, ReviewKind, ReviewVerdict
from co_scientist.models.run import Budget, LiteratureSourceKind, Run, RunConfiguration
from co_scientist.models.telemetry import AgentTask
from co_scientist.models.tournament import MatchFormat
from co_scientist.providers.base import SourceRef, StopKind
from co_scientist.providers.fake import FakeModelProvider, RecordedResponse, Recording
from co_scientist.providers.registry import (
    AgentLLM,
    AgentPlan,
    InvalidOutputError,
    LiteratureMode,
    StructuredMode,
)

PROFILE = ModelProfile(name="opus", provider="anthropic", model="claude-opus-5-5")
SCORES = {k: 4 for k in ("correctness", "novelty", "quality", "testability", "safety")}


def make_ctx(
    memory: SQLiteMemory,
    agent: AgentName,
    responses: list[RecordedResponse],
    literature: LiteratureMode = LiteratureMode.BUILTIN,
) -> AgentContext:
    goal = ResearchGoal(text="Explain X")
    memory.put(goal)
    run = Run(
        goal_id=goal.id,
        config=RunConfiguration(
            goal_id=goal.id,
            budget=Budget(max_iterations=1),
            default_model="opus",
            evaluation_criteria=["Novel"],
        ),
    )
    memory.put(run)
    provider = FakeModelProvider(PROFILE, [Recording(match="", responses=responses, cycle=False)])
    plan = AgentPlan(
        agent=agent,
        profile="opus",
        provider="anthropic",
        model="claude-opus-5-5",
        structured=StructuredMode.NATIVE,
        literature=literature,
        literature_source=LiteratureSourceKind.BUILTIN,
        debate=True,
    )
    return AgentContext(
        run=run,
        goal=goal,
        memory=memory,
        llm=AgentLLM(agent, PROFILE, provider, ModelSettings(), lambda _: None, run.id, "task_1"),
        plan=plan,
        literature=None,
        collector=SourceCollector(run.id),
    )


def hypothesis(ctx: AgentContext, title: str = "Hypothesis 1") -> Hypothesis:
    h = Hypothesis(
        run_id=ctx.run.id,
        title=title,
        summary="Summary",
        rationale="Why",
        experiment="How",
        provenance=Provenance(agent=AgentName.GENERATION, method="debate"),
    )
    ctx.memory.put(h)
    return h


async def test_generation_fills_provenance_and_drops_invented_citations(
    memory: SQLiteMemory,
) -> None:
    response = RecordedResponse(
        json={
            "hypotheses": [
                {
                    "title": "T1",
                    "summary": "S1",
                    "rationale": "R1",
                    "experiment": "E1",
                    "citations": ["https://doi.org/10.1/real", "https://invented.example/x"],
                }
            ]
        },
        sources=[SourceRef(url="https://doi.org/10.1/real", title="Real paper")],
    )
    ctx = make_ctx(memory, AgentName.GENERATION, [response])
    task = AgentTask(
        run_id=ctx.run.id, agent=AgentName.GENERATION, payload={"method": "debate", "count": 1}
    )
    result = await GenerationAgent().run(task, ctx)

    assert len(result.hypotheses) == 1
    h = result.hypotheses[0]
    assert (h.title, h.summary, h.rationale, h.experiment) == ("T1", "S1", "R1", "E1")
    assert h.status == HypothesisStatus.NEW
    p = h.provenance
    assert p.agent == AgentName.GENERATION and p.method == "debate"
    assert p.model_profile == "opus" and p.provider == "anthropic"
    assert p.prompt_version == "generation_debate@1" and p.task_id == task.id
    source_ids = {s.id for s in result.sources}
    assert h.citations and set(h.citations) <= source_ids
    assert any("unretrieved citation" in n for n in result.notes)


async def test_generation_rejects_unknown_method(memory: SQLiteMemory) -> None:
    ctx = make_ctx(memory, AgentName.GENERATION, [RecordedResponse(json={"hypotheses": []})])
    task = AgentTask(run_id=ctx.run.id, agent=AgentName.GENERATION, payload={"method": "telepathy"})
    with pytest.raises(ValueError, match="unknown generation method"):
        await GenerationAgent().run(task, ctx)


async def test_generation_invalid_output_is_retryable(memory: SQLiteMemory) -> None:
    ctx = make_ctx(
        memory,
        AgentName.GENERATION,
        [RecordedResponse(text="not json"), RecordedResponse(text="still not")],
    )
    task = AgentTask(
        run_id=ctx.run.id, agent=AgentName.GENERATION, payload={"method": "debate", "count": 1}
    )
    with pytest.raises(InvalidOutputError) as info:
        await GenerationAgent().run(task, ctx)
    assert info.value.retryable


@pytest.mark.parametrize(
    ("verdict", "scores", "expected"),
    [
        ("pass", SCORES, ReviewVerdict.PASS),
        ("fail", SCORES, ReviewVerdict.FAIL),
        ("unsafe", SCORES, ReviewVerdict.UNSAFE),
        ("pass", {**SCORES, "safety": 1}, ReviewVerdict.UNSAFE),  # a safety score of 1 wins
    ],
)
async def test_reflection_verdicts(
    memory: SQLiteMemory, verdict: str, scores: dict[str, int], expected: ReviewVerdict
) -> None:
    ctx = make_ctx(
        memory,
        AgentName.REFLECTION,
        [
            RecordedResponse(
                json={
                    "scores": scores,
                    "verdict": verdict,
                    "critique": "Critique.",
                    "unsupported_claims": ["claim A"],
                    "citations": [],
                }
            )
        ],
    )
    h = hypothesis(ctx)
    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.REFLECTION,
        payload={"hypothesis_id": h.id, "kind": ReviewKind.INITIAL.value},
    )
    result = await ReflectionAgent().run(task, ctx)
    review = result.reviews[0]
    assert review.verdict == expected
    assert review.reviewer == Reviewer.REFLECTION and review.kind == ReviewKind.INITIAL
    assert review.scores == scores
    assert "claim A" in review.critique


async def test_reflection_rejects_unsupported_kind(memory: SQLiteMemory) -> None:
    ctx = make_ctx(memory, AgentName.REFLECTION, [RecordedResponse(text="{}")])
    h = hypothesis(ctx)
    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.REFLECTION,
        payload={"hypothesis_id": h.id, "kind": ReviewKind.SIMULATION.value},
    )
    with pytest.raises(ValueError, match="not supported yet"):
        await ReflectionAgent().run(task, ctx)


@pytest.mark.parametrize(("winner", "expects_winner"), [("A", "a"), ("B", "b"), ("none", None)])
async def test_ranking_match_output(
    memory: SQLiteMemory, winner: str, expects_winner: str | None
) -> None:
    ctx = make_ctx(
        memory,
        AgentName.RANKING,
        [
            RecordedResponse(
                json={"transcript": "Debate.", "winner": winner, "rationale": "because"}
            )
        ],
    )
    a, b = hypothesis(ctx, "A"), hypothesis(ctx, "B")
    memory.put(
        Review(
            run_id=ctx.run.id,
            hypothesis_id=a.id,
            reviewer=Reviewer.REFLECTION,
            kind=ReviewKind.FULL,
            scores=SCORES,
            verdict=ReviewVerdict.PASS,
            critique="good",
        )
    )
    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.RANKING,
        payload={"a_id": a.id, "b_id": b.id, "format": MatchFormat.DEBATE.value},
    )
    result = await RankingAgent().run(task, ctx)
    match = result.matches[0]
    assert match.format == MatchFormat.DEBATE
    assert match.elo_before == match.elo_after  # the Supervisor applies Elo
    expected_id = {"a": a.id, "b": b.id}.get(expects_winner or "")
    assert match.winner_id == expected_id
    assert "because" in match.transcript
    # Reviews of the hypotheses are put in front of the judge.
    system = ctx.llm.provider.calls[0]["system"]  # type: ignore[attr-defined]
    assert "good" in system and "(no reviews)" in system


async def test_ranking_downgrades_debate_on_small_context(memory: SQLiteMemory) -> None:
    ctx = make_ctx(
        memory,
        AgentName.RANKING,
        [RecordedResponse(json={"transcript": "t", "winner": "A", "rationale": "r"})],
    )
    ctx.plan = AgentPlan(**{**ctx.plan.__dict__, "debate": False})
    a, b = hypothesis(ctx, "A"), hypothesis(ctx, "B")
    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.RANKING,
        payload={"a_id": a.id, "b_id": b.id, "format": MatchFormat.DEBATE.value},
    )
    result = await RankingAgent().run(task, ctx)
    assert result.matches[0].format == MatchFormat.SINGLE_TURN
    assert any("downgraded" in n for n in result.notes)


async def test_refusal_propagates_from_any_agent(memory: SQLiteMemory) -> None:
    from co_scientist.providers.base import RefusalError

    ctx = make_ctx(memory, AgentName.REFLECTION, [RecordedResponse(text="", stop=StopKind.REFUSAL)])
    h = hypothesis(ctx)
    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.REFLECTION,
        payload={"hypothesis_id": h.id, "kind": ReviewKind.INITIAL.value},
    )
    with pytest.raises(RefusalError) as info:
        await ReflectionAgent().run(task, ctx)
    assert not info.value.retryable
