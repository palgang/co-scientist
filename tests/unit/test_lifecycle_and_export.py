"""Regression tests for review-driven lifecycle edges and export redaction (FR-021)."""

from __future__ import annotations

from co_scientist import export
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal, SafetyVerdict
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus, Provenance
from co_scientist.models.review import Review, Reviewer, ReviewKind, ReviewVerdict
from co_scientist.models.run import Budget, Run, RunConfiguration, RunStatus
from co_scientist.models.tournament import Cluster, MatchFormat, TournamentMatch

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
