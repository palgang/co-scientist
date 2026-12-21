from pathlib import Path

import pytest

from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.memory.store import NotFoundError
from co_scientist.models import (
    AgentName,
    AgentTask,
    Budget,
    Cluster,
    Hypothesis,
    MatchFormat,
    MetaReview,
    ModelCallRecord,
    Provenance,
    ResearchGoal,
    Review,
    Reviewer,
    ReviewKind,
    ReviewVerdict,
    Run,
    RunConfiguration,
    SourceRecord,
    TournamentMatch,
)
from co_scientist.models.base import Record


def samples() -> list[Record]:
    goal = ResearchGoal(text="Explain X", constraints=["cheap"])
    run = Run(
        goal_id=goal.id,
        config=RunConfiguration(
            goal_id=goal.id, budget=Budget(max_iterations=1), default_model="m"
        ),
    )
    h = Hypothesis(
        run_id=run.id, summary="s", provenance=Provenance(method="debate", parent_ids=["p"])
    )
    return [
        goal,
        run,
        h,
        Review(
            run_id=run.id,
            hypothesis_id=h.id,
            reviewer=Reviewer.REFLECTION,
            kind=ReviewKind.FULL,
            scores={"novelty": 4},
            verdict=ReviewVerdict.PASS,
        ),
        TournamentMatch(
            run_id=run.id,
            a_id=h.id,
            b_id="hyp_2",
            format=MatchFormat.DEBATE,
            winner_id=h.id,
            elo_before=(1200, 1200),
            elo_after=(1216, 1184),
        ),
        Cluster(run_id=run.id, member_ids=[h.id], duplicate_pairs=[(h.id, "hyp_2")]),
        MetaReview(run_id=run.id, iteration=1, kind="feedback", content="c"),
        SourceRecord(run_id=run.id, url="https://doi.org/x", title="t"),
        AgentTask(run_id=run.id, agent=AgentName.GENERATION, payload={"count": 3}),
        ModelCallRecord(
            run_id=run.id,
            agent=AgentName.RANKING,
            model_profile="m",
            provider="anthropic",
            model="m",
        ),
    ]


@pytest.mark.parametrize("record", samples(), ids=lambda r: r.KIND)
def test_round_trip(memory: SQLiteMemory, record: Record) -> None:
    memory.put(record)
    loaded = memory.get(type(record), record.id)
    assert loaded.model_dump(exclude={"updated_at"}) == record.model_dump(exclude={"updated_at"})


def test_list_by_run_and_persistence(tmp_path: Path) -> None:
    path = tmp_path / "db.sqlite"
    store = SQLiteMemory(path)
    a = Hypothesis(run_id="r1", summary="a", provenance=Provenance(method="m"))
    b = Hypothesis(run_id="r2", summary="b", provenance=Provenance(method="m"))
    store.put(a)
    store.put(b)
    store.close()
    reopened = SQLiteMemory(path)
    assert [h.id for h in reopened.list(Hypothesis, run_id="r1")] == [a.id]
    assert len(reopened.list(Hypothesis)) == 2
    with pytest.raises(NotFoundError):
        reopened.get(Hypothesis, "missing")
    assert reopened.find(Hypothesis, "missing") is None
    reopened.close()


def test_invalid_records_rejected() -> None:
    with pytest.raises(ValueError):
        TournamentMatch(
            run_id="r",
            a_id="x",
            b_id="x",
            format=MatchFormat.DEBATE,
            elo_before=(1, 1),
            elo_after=(1, 1),
        )
    with pytest.raises(ValueError):
        TournamentMatch(
            run_id="r",
            a_id="x",
            b_id="y",
            format=MatchFormat.DEBATE,
            winner_id=None,
            elo_before=(1, 1),
            elo_after=(2, 0),
        )
    with pytest.raises(ValueError):
        Review(
            run_id="r",
            hypothesis_id="h",
            reviewer=Reviewer.REFLECTION,
            kind=ReviewKind.FULL,
            scores={"novelty": 9},
            verdict=ReviewVerdict.PASS,
        )


def test_source_and_review_credibility_fields_round_trip(memory: SQLiteMemory) -> None:
    """specs/007 FR-005, FR-009, FR-010, FR-015: new fields persist."""
    from co_scientist.models.review import EvidenceStrength
    from co_scientist.models.telemetry import DoiCheck, SourceKind

    source = SourceRecord(
        run_id="run_1",
        url="https://doi.org/10.1/x",
        title="t",
        kind=SourceKind.PREPRINT,
        retracted=True,
        doi="10.1/x",
        doi_check=DoiCheck.VERIFIED,
    )
    review = Review(
        run_id="run_1",
        hypothesis_id="hyp_1",
        reviewer=Reviewer.REFLECTION,
        kind=ReviewKind.FULL,
        verdict=ReviewVerdict.PASS,
        evidence_strength=EvidenceStrength.WEAK,
    )
    memory.put(source)
    memory.put(review)
    assert memory.get(SourceRecord, source.id) == source
    assert memory.get(Review, review.id).evidence_strength == EvidenceStrength.WEAK


def test_records_from_before_credibility_fields_still_load(memory: SQLiteMemory) -> None:
    """specs/007 FR-017: stored JSON without the new fields reads with defaults."""
    from co_scientist.models.telemetry import DoiCheck, SourceKind

    old_source = SourceRecord(run_id="run_1", url="https://example.org", title="t")
    old_review = Review(
        run_id="run_1",
        hypothesis_id="hyp_1",
        reviewer=Reviewer.REFLECTION,
        kind=ReviewKind.FULL,
        verdict=ReviewVerdict.PASS,
    )
    source_json = old_source.model_dump(
        mode="json", exclude={"kind", "retracted", "doi", "doi_check", "retrieved_from"}
    )
    review_json = old_review.model_dump(mode="json", exclude={"evidence_strength"})
    loaded = SourceRecord.model_validate(source_json)
    assert (loaded.kind, loaded.retracted, loaded.doi, loaded.doi_check) == (
        SourceKind.UNKNOWN,
        False,
        None,
        DoiCheck.NOT_CHECKED,
    )
    assert Review.model_validate(review_json).evidence_strength is None
