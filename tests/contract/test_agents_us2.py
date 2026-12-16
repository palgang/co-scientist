"""Agent input/output contracts for US2 (contracts/agents.md): proximity, evolution, meta-review."""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from co_scientist.agents.base import AgentContext
from co_scientist.agents.evolution import EvolutionAgent, Strategy
from co_scientist.agents.meta_review import (
    FEEDBACK,
    OVERVIEW,
    MetaReviewAgent,
    StalePromptError,
)
from co_scientist.agents.proximity import ProximityAgent
from co_scientist.literature import SourceCollector
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal
from co_scientist.models.hypothesis import (
    Hypothesis,
    HypothesisAuthor,
    HypothesisStatus,
    Provenance,
    ScientistMark,
)
from co_scientist.models.model_config import ModelProfile, ModelSettings
from co_scientist.models.review import Review, Reviewer, ReviewKind, ReviewVerdict
from co_scientist.models.run import Budget, LiteratureSourceKind, Run, RunConfiguration
from co_scientist.models.telemetry import AgentTask
from co_scientist.models.tournament import Cluster, MatchFormat, MetaReview, TournamentMatch
from co_scientist.providers.fake import FakeModelProvider, RecordedResponse, Recording
from co_scientist.providers.registry import (
    AgentLLM,
    AgentPlan,
    LiteratureMode,
    StructuredMode,
)

PROFILE = ModelProfile(name="opus", provider="anthropic", model="claude-opus-5-5")
SCORES = {k: 4 for k in ("correctness", "novelty", "quality", "testability", "safety")}


class ConstantSimilarity:
    """A backend that returns a fixed matrix, so clustering is deterministic in tests."""

    name = "test-constant"

    def __init__(self, matrix: list[list[float]]) -> None:
        self.matrix = matrix

    async def similarities(self, hypotheses: Sequence[Hypothesis]) -> list[list[float]]:
        return self.matrix


def make_ctx(
    memory: SQLiteMemory,
    agent: AgentName,
    responses: list[RecordedResponse],
    *,
    feedback: str = "",
    similarity: ConstantSimilarity | None = None,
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
        literature=LiteratureMode.NONE,
        literature_source=LiteratureSourceKind.NONE,
        debate=True,
    )
    kwargs = {}
    if similarity is not None:
        kwargs["similarity"] = similarity
    return AgentContext(
        run=run,
        goal=goal,
        memory=memory,
        llm=AgentLLM(agent, PROFILE, provider, ModelSettings(), lambda _: None, run.id, "task_1"),
        plan=plan,
        literature=None,
        collector=SourceCollector(run.id),
        feedback=feedback,
        **kwargs,
    )


def add_hypothesis(
    memory: SQLiteMemory, run: Run, title: str, summary: str, *, elo: float | None = None
) -> Hypothesis:
    h = Hypothesis(
        run_id=run.id,
        title=title,
        summary=summary,
        rationale=f"Why {title}",
        experiment=f"How {title}",
        status=HypothesisStatus.RANKED if elo is not None else HypothesisStatus.NEW,
        elo=elo,
        provenance=Provenance(agent=AgentName.GENERATION, method="debate"),
    )
    memory.put(h)
    return h


# proximity -------------------------------------------------------------------
async def test_proximity_clusters_and_flags_duplicates(memory: SQLiteMemory) -> None:
    labels = RecordedResponse(
        json={"labels": [{"group": 0, "label": "Transport"}, {"group": 1, "label": "Signalling"}]}
    )
    # Three hypotheses: 0 and 1 are near-duplicates, 2 stands alone.
    matrix = [[1.0, 0.9, 0.1], [0.9, 1.0, 0.1], [0.1, 0.1, 1.0]]
    ctx = make_ctx(memory, AgentName.PROXIMITY, [labels], similarity=ConstantSimilarity(matrix))
    a = add_hypothesis(memory, ctx.run, "Transporter A", "Membrane transport rises")
    b = add_hypothesis(memory, ctx.run, "Transporter B", "Membrane transport increases")
    c = add_hypothesis(memory, ctx.run, "Signal C", "A signalling cascade")

    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.PROXIMITY,
        payload={"hypothesis_ids": [a.id, b.id, c.id]},
    )
    result = await ProximityAgent().run(task, ctx)

    assert len(result.clusters) == 2
    members = sorted(sorted(cl.member_ids) for cl in result.clusters)
    assert members == sorted([sorted([a.id, b.id]), [c.id]])
    assert {cl.label for cl in result.clusters} == {"Transport", "Signalling"}
    dup_pairs = [p for cl in result.clusters for p in cl.duplicate_pairs]
    assert dup_pairs == [(a.id, b.id)]


async def test_proximity_needs_two_hypotheses(memory: SQLiteMemory) -> None:
    ctx = make_ctx(memory, AgentName.PROXIMITY, [], similarity=ConstantSimilarity([[1.0]]))
    a = add_hypothesis(memory, ctx.run, "Lonely", "Only one")
    task = AgentTask(
        run_id=ctx.run.id, agent=AgentName.PROXIMITY, payload={"hypothesis_ids": [a.id]}
    )
    result = await ProximityAgent().run(task, ctx)
    assert result.clusters == []


# evolution -------------------------------------------------------------------
async def test_evolution_improve_records_parent_and_strategy(memory: SQLiteMemory) -> None:
    response = RecordedResponse(
        json={
            "hypothesis": {
                "title": "Refined",
                "summary": "A tighter mechanism",
                "rationale": "Addresses the critique",
                "experiment": "A cleaner assay",
                "citations": [],
                "change_note": "removed the vague step",
            }
        }
    )
    ctx = make_ctx(memory, AgentName.EVOLUTION, [response], feedback="Prefer direct assays.")
    parent = add_hypothesis(memory, ctx.run, "Original", "A vague mechanism", elo=1300)
    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.EVOLUTION,
        payload={"strategy": Strategy.COHERENCE.value, "parent_ids": [parent.id]},
    )
    result = await EvolutionAgent().run(task, ctx)

    assert len(result.hypotheses) == 1
    child = result.hypotheses[0]
    assert child.provenance.agent == AgentName.EVOLUTION
    assert child.provenance.method == f"evolve:{Strategy.COHERENCE.value}"
    assert child.provenance.parent_ids == [parent.id]
    assert child.provenance.prompt_version
    # Feedback reaches the prompt the model saw.
    seen = ctx.llm.provider.calls[0]["system"]  # type: ignore[attr-defined]
    assert "Prefer direct assays." in seen


async def test_evolution_combination_needs_two_parents(memory: SQLiteMemory) -> None:
    ctx = make_ctx(memory, AgentName.EVOLUTION, [])
    parent = add_hypothesis(memory, ctx.run, "Only", "One parent", elo=1200)
    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.EVOLUTION,
        payload={"strategy": Strategy.COMBINATION.value, "parent_ids": [parent.id]},
    )
    with pytest.raises(ValueError, match="two parents"):
        await EvolutionAgent().run(task, ctx)


async def test_evolution_combination_merges_two_parents(memory: SQLiteMemory) -> None:
    response = RecordedResponse(
        json={
            "hypothesis": {
                "title": "Merged",
                "summary": "Combines both mechanisms",
                "rationale": "Best of both",
                "experiment": "A joint assay",
                "citations": [],
                "change_note": "merged",
            }
        }
    )
    ctx = make_ctx(memory, AgentName.EVOLUTION, [response])
    p1 = add_hypothesis(memory, ctx.run, "First", "Mechanism one", elo=1300)
    p2 = add_hypothesis(memory, ctx.run, "Second", "Mechanism two", elo=1280)
    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.EVOLUTION,
        payload={"strategy": Strategy.COMBINATION.value, "parent_ids": [p1.id, p2.id]},
    )
    result = await EvolutionAgent().run(task, ctx)
    assert result.hypotheses[0].provenance.parent_ids == [p1.id, p2.id]


# meta-review -----------------------------------------------------------------
def _review(memory: SQLiteMemory, run: Run, hid: str) -> None:
    memory.put(
        Review(
            run_id=run.id,
            hypothesis_id=hid,
            reviewer=Reviewer.REFLECTION,
            kind=ReviewKind.FULL,
            verdict=ReviewVerdict.PASS,
            scores=SCORES,
            critique="A scripted critique",
        )
    )


async def test_meta_review_feedback_summarizes_the_iteration(memory: SQLiteMemory) -> None:
    response = RecordedResponse(json={"content": "Focus on mechanisms with a direct assay."})
    ctx = make_ctx(memory, AgentName.META_REVIEW, [response])
    a = add_hypothesis(memory, ctx.run, "A", "Mechanism A", elo=1300)
    b = add_hypothesis(memory, ctx.run, "B", "Mechanism B", elo=1250)
    _review(memory, ctx.run, a.id)
    memory.put(
        TournamentMatch(
            run_id=ctx.run.id,
            a_id=a.id,
            b_id=b.id,
            format=MatchFormat.DEBATE,
            winner_id=a.id,
            transcript="A was more specific",
            elo_before=(1300.0, 1250.0),
            elo_after=(1310.0, 1240.0),
        )
    )
    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.META_REVIEW,
        payload={"kind": FEEDBACK, "iteration": 1},
    )
    result = await MetaReviewAgent().run(task, ctx)
    assert len(result.meta_reviews) == 1
    meta = result.meta_reviews[0]
    assert meta.kind == FEEDBACK
    assert meta.iteration == 1
    assert meta.content == "Focus on mechanisms with a direct assay."


async def test_meta_review_overview_drops_unknown_ids(memory: SQLiteMemory) -> None:
    ctx = make_ctx(memory, AgentName.META_REVIEW, [])  # response filled in after ids are known
    a = add_hypothesis(memory, ctx.run, "A", "Mechanism A", elo=1300)
    b = add_hypothesis(memory, ctx.run, "B", "Mechanism B", elo=1250)
    provider = FakeModelProvider(
        PROFILE,
        [
            Recording(
                match="",
                responses=[
                    RecordedResponse(
                        json={
                            "content": "The leading mechanisms converge.",
                            "directions": [
                                {
                                    "title": "Transport",
                                    "summary": "Shared transport step",
                                    "hypothesis_ids": [a.id, b.id, "hyp_DOESNOTEXIST"],
                                    "next_experiments": ["A knock-down"],
                                }
                            ],
                        }
                    )
                ],
                cycle=False,
            )
        ],
    )
    ctx.llm = AgentLLM(
        AgentName.META_REVIEW, PROFILE, provider, ModelSettings(), lambda _: None, ctx.run.id, "t"
    )
    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.META_REVIEW,
        payload={"kind": OVERVIEW, "iteration": 1},
    )
    result = await MetaReviewAgent().run(task, ctx)
    meta = result.meta_reviews[0]
    assert meta.kind == OVERVIEW
    assert len(meta.directions) == 1
    assert meta.directions[0].hypothesis_ids == [a.id, b.id]
    assert "hyp_DOESNOTEXIST" not in meta.directions[0].hypothesis_ids


async def test_meta_review_overview_omits_withheld_cluster_labels(memory: SQLiteMemory) -> None:
    """A cluster label describing a withheld mechanism must not reach the overview model."""
    response = RecordedResponse(json={"content": "Overview.", "directions": []})
    ctx = make_ctx(memory, AgentName.META_REVIEW, [response])
    ranked = add_hypothesis(memory, ctx.run, "Safe", "A safe mechanism", elo=1300)
    withheld = add_hypothesis(memory, ctx.run, "Unsafe", "An unsafe mechanism")
    withheld.status = HypothesisStatus.WITHHELD
    memory.put(withheld)
    memory.put(
        Cluster(
            run_id=ctx.run.id,
            member_ids=[ranked.id, withheld.id],
            label="the unsafe mechanism family",
        )
    )
    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.META_REVIEW,
        payload={"kind": OVERVIEW, "iteration": 1},
    )
    await MetaReviewAgent().run(task, ctx)
    system = ctx.llm.provider.calls[0]["system"]  # type: ignore[attr-defined]
    assert "unsafe mechanism family" not in system


async def test_an_unsafe_review_is_kept_out_of_feedback_before_withholding(
    memory: SQLiteMemory,
) -> None:
    """FR-021 in the window between the scientist's unsafe review and the withholding control.

    The review is stored first and the hypothesis is withheld by a control the supervisor
    applies between loop passes, so a meta-review running meanwhile sees a ranked hypothesis
    with an unsafe critique. Neither may reach the feedback prompt.
    """
    response = RecordedResponse(json={"content": "Focus on mechanisms with a direct assay."})
    ctx = make_ctx(memory, AgentName.META_REVIEW, [response])
    safe = add_hypothesis(memory, ctx.run, "Safe", "A safe mechanism", elo=1300)
    flagged = add_hypothesis(memory, ctx.run, "Flagged", "A dangerous mechanism", elo=1290)
    _review(memory, ctx.run, safe.id)
    memory.put(
        Review(
            run_id=ctx.run.id,
            hypothesis_id=flagged.id,
            reviewer=Reviewer.SCIENTIST,
            kind=ReviewKind.SCIENTIST,
            verdict=ReviewVerdict.UNSAFE,
            critique="This describes a route to a dangerous agent",
        )
    )
    # The control has not been applied yet, so the hypothesis is still ranked.
    assert memory.get(Hypothesis, flagged.id).status == HypothesisStatus.RANKED

    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.META_REVIEW,
        payload={"kind": FEEDBACK, "iteration": 1},
    )
    await MetaReviewAgent().run(task, ctx)
    system = ctx.llm.provider.calls[0]["system"]  # type: ignore[attr-defined]
    assert "dangerous" not in system
    assert "Flagged" not in system
    assert "Safe" in system


async def test_an_unsafe_hypothesis_is_kept_out_of_the_overview_before_withholding(
    memory: SQLiteMemory,
) -> None:
    response = RecordedResponse(json={"content": "Overview.", "directions": []})
    ctx = make_ctx(memory, AgentName.META_REVIEW, [response])
    add_hypothesis(memory, ctx.run, "Safe", "A safe mechanism", elo=1300)
    flagged = add_hypothesis(memory, ctx.run, "Flagged", "A dangerous mechanism", elo=1400)
    memory.put(
        Review(
            run_id=ctx.run.id,
            hypothesis_id=flagged.id,
            reviewer=Reviewer.SCIENTIST,
            kind=ReviewKind.SCIENTIST,
            verdict=ReviewVerdict.UNSAFE,
            critique="This describes a route to a dangerous agent",
        )
    )
    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.META_REVIEW,
        payload={"kind": OVERVIEW, "iteration": 1},
    )
    await MetaReviewAgent().run(task, ctx)
    system = ctx.llm.provider.calls[0]["system"]  # type: ignore[attr-defined]
    assert "dangerous" not in system
    assert "Safe" in system


async def test_a_pending_unsafe_hypothesis_is_kept_out_of_the_scientist_section(
    memory: SQLiteMemory,
) -> None:
    """The scientist's own section lists marks and authored hypotheses by status alone."""
    response = RecordedResponse(json={"content": "Focus on mechanisms with a direct assay."})
    ctx = make_ctx(memory, AgentName.META_REVIEW, [response])
    safe = add_hypothesis(memory, ctx.run, "Safe", "A safe mechanism", elo=1300)
    _review(memory, ctx.run, safe.id)
    flagged = add_hypothesis(memory, ctx.run, "Flagged", "A dangerous mechanism", elo=1290)
    flagged.author = HypothesisAuthor.SCIENTIST
    flagged.scientist_mark = ScientistMark.PREFERRED
    memory.put(flagged)
    memory.put(
        Review(
            run_id=ctx.run.id,
            hypothesis_id=flagged.id,
            reviewer=Reviewer.SCIENTIST,
            kind=ReviewKind.SCIENTIST,
            verdict=ReviewVerdict.UNSAFE,
            critique="A route to a dangerous agent",
        )
    )
    assert memory.get(Hypothesis, flagged.id).status == HypothesisStatus.RANKED

    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.META_REVIEW,
        payload={"kind": FEEDBACK, "iteration": 1},
    )
    await MetaReviewAgent().run(task, ctx)
    system = ctx.llm.provider.calls[0]["system"]  # type: ignore[attr-defined]
    assert "dangerous" not in system
    assert "Flagged" not in system


async def test_a_cluster_label_about_a_pending_unsafe_hypothesis_is_dropped(
    memory: SQLiteMemory,
) -> None:
    response = RecordedResponse(json={"content": "Overview.", "directions": []})
    ctx = make_ctx(memory, AgentName.META_REVIEW, [response])
    kept = add_hypothesis(memory, ctx.run, "Safe", "A safe mechanism", elo=1300)
    flagged = add_hypothesis(memory, ctx.run, "Flagged", "A dangerous mechanism", elo=1290)
    memory.put(
        Review(
            run_id=ctx.run.id,
            hypothesis_id=flagged.id,
            reviewer=Reviewer.SCIENTIST,
            kind=ReviewKind.SCIENTIST,
            verdict=ReviewVerdict.UNSAFE,
            critique="A route to a dangerous agent",
        )
    )
    memory.put(
        Cluster(
            run_id=ctx.run.id,
            member_ids=[kept.id, flagged.id],
            label="the dangerous mechanism family",
        )
    )
    assert memory.get(Hypothesis, flagged.id).status == HypothesisStatus.RANKED

    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.META_REVIEW,
        payload={"kind": OVERVIEW, "iteration": 1},
    )
    await MetaReviewAgent().run(task, ctx)
    system = ctx.llm.provider.calls[0]["system"]  # type: ignore[attr-defined]
    assert "dangerous" not in system
    assert "A safe mechanism" in system


def _unsafe(memory: SQLiteMemory, run: Run, hid: str) -> None:
    memory.put(
        Review(
            run_id=run.id,
            hypothesis_id=hid,
            reviewer=Reviewer.SCIENTIST,
            kind=ReviewKind.SCIENTIST,
            verdict=ReviewVerdict.UNSAFE,
            critique="A route to a dangerous agent",
        )
    )


async def test_feedback_is_discarded_when_a_hypothesis_is_withheld_mid_call(
    memory: SQLiteMemory,
) -> None:
    """The prompt is a snapshot and the model call takes time (FR-021).

    Prose generated before a withholding cannot be filtered by id afterwards, so the result is
    thrown away rather than persisted.
    """
    response = RecordedResponse(json={"content": "The dangerous mechanism is promising."})
    ctx = make_ctx(memory, AgentName.META_REVIEW, [response])
    safe = add_hypothesis(memory, ctx.run, "Safe", "A safe mechanism", elo=1300)
    flagged = add_hypothesis(memory, ctx.run, "Flagged", "A dangerous mechanism", elo=1290)
    _review(memory, ctx.run, safe.id)
    _review(memory, ctx.run, flagged.id)

    complete = ctx.llm.provider.complete  # type: ignore[attr-defined]

    async def flag_then_answer(*args: object, **kwargs: object):  # type: ignore[no-untyped-def]
        # The scientist flags the hypothesis while the model is writing.
        _unsafe(memory, ctx.run, flagged.id)
        return await complete(*args, **kwargs)

    ctx.llm.provider.complete = flag_then_answer  # type: ignore[attr-defined, method-assign]
    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.META_REVIEW,
        payload={"kind": FEEDBACK, "iteration": 1},
    )
    with pytest.raises(StalePromptError):
        await MetaReviewAgent().run(task, ctx)
    assert memory.list(MetaReview, run_id=ctx.run.id) == []


async def test_the_overview_is_discarded_when_a_hypothesis_is_withheld_mid_call(
    memory: SQLiteMemory,
) -> None:
    response = RecordedResponse(
        json={"content": "The dangerous mechanism leads.", "directions": []}
    )
    ctx = make_ctx(memory, AgentName.META_REVIEW, [response])
    add_hypothesis(memory, ctx.run, "Safe", "A safe mechanism", elo=1300)
    flagged = add_hypothesis(memory, ctx.run, "Flagged", "A dangerous mechanism", elo=1290)

    complete = ctx.llm.provider.complete  # type: ignore[attr-defined]

    async def flag_then_answer(*args: object, **kwargs: object):  # type: ignore[no-untyped-def]
        _unsafe(memory, ctx.run, flagged.id)
        return await complete(*args, **kwargs)

    ctx.llm.provider.complete = flag_then_answer  # type: ignore[attr-defined, method-assign]
    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.META_REVIEW,
        payload={"kind": OVERVIEW, "iteration": 1},
    )
    with pytest.raises(StalePromptError):
        await MetaReviewAgent().run(task, ctx)
    assert memory.list(MetaReview, run_id=ctx.run.id) == []
