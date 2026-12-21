"""Regression tests for review-driven lifecycle edges and export redaction (FR-021)."""

from __future__ import annotations

from co_scientist import export
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal, SafetyVerdict
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus, Provenance
from co_scientist.models.review import Review, Reviewer, ReviewKind, ReviewVerdict
from co_scientist.models.run import Budget, Run, RunConfiguration, RunStatus
from co_scientist.models.tournament import (
    Cluster,
    MatchFormat,
    MetaReview,
    ResearchDirection,
    TournamentMatch,
)

SCORES = {k: 4 for k in ("correctness", "novelty", "quality", "testability", "safety")}


def test_ranked_hypothesis_can_be_rejected_by_deep_verification() -> None:
    """A failing deep review on a ranked leader must not raise (would crash the run)."""
    h = Hypothesis(
        run_id="run_x",
        summary="A ranked hypothesis",
        status=HypothesisStatus.RANKED,
        elo=1300.0,
        provenance=Provenance(agent=AgentName.GENERATION, method="debate"),
    )
    h.transition(HypothesisStatus.REJECTED, "failed deep verification")
    assert h.status == HypothesisStatus.REJECTED


def _goal_run(memory: SQLiteMemory) -> Run:
    goal = ResearchGoal(text="Explain X", safety_verdict=SafetyVerdict.ALLOWED)
    memory.put(goal)
    run = Run(
        goal_id=goal.id,
        status=RunStatus.COMPLETED,
        config=RunConfiguration(
            goal_id=goal.id, budget=Budget(max_iterations=1), default_model="opus"
        ),
    )
    memory.put(run)
    return run


def _hyp(memory: SQLiteMemory, run: Run, status: HypothesisStatus, **kw: object) -> Hypothesis:
    h = Hypothesis(
        run_id=run.id,
        summary=str(kw.get("summary", "secret mechanism")),
        rationale="confidential rationale",
        experiment="confidential experiment",
        status=status,
        elo=kw.get("elo"),  # type: ignore[arg-type]
        provenance=Provenance(agent=AgentName.GENERATION, method="debate"),
    )
    memory.put(h)
    return h


def test_export_excludes_withheld_hypotheses_and_their_traces(memory: SQLiteMemory) -> None:
    run = _goal_run(memory)
    ranked = _hyp(memory, run, HypothesisStatus.RANKED, summary="a safe mechanism", elo=1300.0)
    withheld = _hyp(memory, run, HypothesisStatus.WITHHELD, summary="an unsafe mechanism")
    memory.put(
        Review(
            run_id=run.id,
            hypothesis_id=withheld.id,
            reviewer=Reviewer.REFLECTION,
            kind=ReviewKind.DEEP_VERIFICATION,
            verdict=ReviewVerdict.UNSAFE,
            scores=SCORES,
            critique="unsafe details that must not leak",
        )
    )
    memory.put(
        TournamentMatch(
            run_id=run.id,
            a_id=ranked.id,
            b_id=withheld.id,
            format=MatchFormat.SINGLE_TURN,
            winner_id=ranked.id,
            transcript="debate exposing the unsafe mechanism",
            elo_before=(1300.0, 1200.0),
            elo_after=(1310.0, 1190.0),
        )
    )
    memory.put(
        Cluster(
            run_id=run.id,
            member_ids=[withheld.id],
            label="the unsafe mechanism family",
        )
    )

    data = export.collect(memory, run.id)
    markdown = export.to_markdown(data)
    payload = export.to_json(data)

    for blob in (markdown, payload):
        assert "unsafe mechanism" not in blob
        assert "confidential rationale" not in blob or "a safe mechanism" in blob
        assert "unsafe details that must not leak" not in blob
        assert "debate exposing the unsafe mechanism" not in blob
    assert withheld.id not in markdown
    assert withheld.id not in payload
    assert all(h.id != withheld.id for h in data.other)
    assert not any(withheld.id in (m.a_id, m.b_id) for m in data.matches)
    assert all(withheld.id not in c.member_ids for c in data.clusters)


def test_export_redacts_withheld_seed_text(memory: SQLiteMemory) -> None:
    goal = ResearchGoal(
        text="Explain X",
        safety_verdict=SafetyVerdict.ALLOWED,
        seed_hypotheses=["a scientist's unsafe seed idea"],
    )
    memory.put(goal)
    run = Run(
        goal_id=goal.id,
        status=RunStatus.COMPLETED,
        config=RunConfiguration(
            goal_id=goal.id, budget=Budget(max_iterations=1), default_model="opus"
        ),
    )
    memory.put(run)
    _hyp(memory, run, HypothesisStatus.RANKED, summary="a safe ranked idea", elo=1300.0)
    payload = export.to_json(export.collect(memory, run.id))
    assert "unsafe seed idea" not in payload


def _meta(memory: SQLiteMemory, run: Run, kind: str, hyp_ids: list[str], text: str) -> MetaReview:
    meta = MetaReview(
        run_id=run.id,
        kind=kind,
        iteration=1,
        content=text,
        directions=[
            ResearchDirection(
                title="A direction",
                summary="It groups the leaders",
                hypothesis_ids=hyp_ids,
                next_experiments=["Knock it down"],
            )
        ],
    )
    memory.put(meta)
    return meta


def test_export_drops_an_overview_written_before_a_withholding(memory: SQLiteMemory) -> None:
    """Prose cannot be filtered by id, so an overview older than the withholding goes whole."""
    run = _goal_run(memory)
    kept = _hyp(memory, run, HypothesisStatus.RANKED, summary="A safe mechanism")
    withheld = _hyp(memory, run, HypothesisStatus.RANKED, summary="A dangerous mechanism")
    _meta(memory, run, export.OVERVIEW, [kept.id, withheld.id], "The dangerous mechanism leads.")
    # The scientist withholds it after the overview was written.
    withheld.transition(HypothesisStatus.WITHHELD, "the scientist flagged it as unsafe")
    memory.put(withheld)

    data = export.collect(memory, run.id)
    assert data.overview is None
    rendered = export.to_markdown(data)
    assert "dangerous" not in rendered
    assert withheld.id not in rendered


def test_export_keeps_a_later_overview_but_drops_the_withheld_id(memory: SQLiteMemory) -> None:
    run = _goal_run(memory)
    kept = _hyp(memory, run, HypothesisStatus.RANKED, summary="A safe mechanism")
    withheld = _hyp(memory, run, HypothesisStatus.RANKED, summary="A dangerous mechanism")
    withheld.transition(HypothesisStatus.WITHHELD, "the scientist flagged it as unsafe")
    memory.put(withheld)
    _meta(memory, run, export.OVERVIEW, [kept.id, withheld.id], "The safe mechanism leads.")

    data = export.collect(memory, run.id)
    assert data.overview is not None
    assert data.overview.directions[0].hypothesis_ids == [kept.id]
    rendered = export.to_markdown(data)
    assert withheld.id not in rendered
    assert "safe mechanism leads" in rendered


def test_export_withholds_an_unsafe_hypothesis_before_the_control_is_applied(
    memory: SQLiteMemory,
) -> None:
    run = _goal_run(memory)
    kept = _hyp(memory, run, HypothesisStatus.RANKED, summary="A safe mechanism")
    flagged = _hyp(memory, run, HypothesisStatus.RANKED, summary="A dangerous mechanism")
    memory.put(
        Review(
            run_id=run.id,
            hypothesis_id=flagged.id,
            reviewer=Reviewer.SCIENTIST,
            kind=ReviewKind.SCIENTIST,
            verdict=ReviewVerdict.UNSAFE,
            critique="A route to a dangerous agent",
        )
    )
    assert memory.get(Hypothesis, flagged.id).status == HypothesisStatus.RANKED

    data = export.collect(memory, run.id)
    assert [h.id for h in data.ranked] == [kept.id]
    rendered = export.to_markdown(data)
    assert "dangerous" not in rendered


def test_export_drops_an_overview_written_before_a_pending_unsafe_review(
    memory: SQLiteMemory,
) -> None:
    """Before the control is applied the hypothesis is untouched, so the review's time counts."""
    run = _goal_run(memory)
    kept = _hyp(memory, run, HypothesisStatus.RANKED, summary="A safe mechanism")
    flagged = _hyp(memory, run, HypothesisStatus.RANKED, summary="A dangerous mechanism")
    _meta(memory, run, export.OVERVIEW, [kept.id, flagged.id], "The dangerous mechanism leads.")
    memory.put(
        Review(
            run_id=run.id,
            hypothesis_id=flagged.id,
            reviewer=Reviewer.SCIENTIST,
            kind=ReviewKind.SCIENTIST,
            verdict=ReviewVerdict.UNSAFE,
            critique="A route to a dangerous agent",
        )
    )
    assert memory.get(Hypothesis, flagged.id).status == HypothesisStatus.RANKED

    data = export.collect(memory, run.id)
    assert data.overview is None
    rendered = export.to_markdown(data)
    assert "dangerous" not in rendered


def test_visible_meta_reviews_apply_the_export_filter(memory: SQLiteMemory) -> None:
    """The run page reads meta-reviews through the export's own filter (specs/005 FR-005)."""
    run = _goal_run(memory)
    kept = _hyp(memory, run, HypothesisStatus.RANKED, summary="A safe mechanism")
    withheld = _hyp(memory, run, HypothesisStatus.RANKED, summary="A dangerous mechanism")
    _meta(memory, run, export.OVERVIEW, [kept.id, withheld.id], "The dangerous mechanism leads.")
    withheld.transition(HypothesisStatus.WITHHELD, "the scientist flagged it as unsafe")
    memory.put(withheld)
    later = _meta(memory, run, "feedback", [kept.id, withheld.id], "Focus on the safe one.")

    shown = export.visible_meta_reviews(memory, run.id)
    assert [m.id for m in shown] == [later.id]
    assert shown[0].directions[0].hypothesis_ids == [kept.id]
    data = export.collect(memory, run.id)
    assert data.overview is None
    assert [m.model_dump() for m in data.feedback] == [m.model_dump() for m in shown]
