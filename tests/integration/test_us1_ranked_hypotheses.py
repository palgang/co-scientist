"""User Story 1 end to end with recorded model responses (SC-001, SC-002, FR-020)."""

from __future__ import annotations

from pathlib import Path

import pytest

from co_scientist.config import builtin_config
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.goal import ResearchGoal, SafetyVerdict
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus
from co_scientist.models.model_config import ModelProfile
from co_scientist.models.review import Review
from co_scientist.models.run import Budget, RunStatus, StopReason
from co_scientist.models.telemetry import ModelCallRecord, SourceRecord
from co_scientist.models.tournament import TournamentMatch
from co_scientist.providers.fake import FakeModelProvider
from co_scientist.providers.registry import ProviderRegistry
from co_scientist.supervisor.supervisor import GoalRefusedError, Supervisor
from tests.conftest import FIXTURES

RECORDINGS = FIXTURES / "recordings" / "us1" / "recordings.json"


def registry_from(path: Path, profiles: dict[str, ModelProfile]) -> ProviderRegistry:
    return ProviderRegistry(
        profiles, factory=lambda profile: FakeModelProvider.from_file(profile, path)
    )


@pytest.fixture
def supervisor(memory: SQLiteMemory) -> Supervisor:
    config = builtin_config()
    return Supervisor(memory, registry_from(RECORDINGS, config.profiles), seed=7)


async def run_once(memory: SQLiteMemory, supervisor: Supervisor, **budget: object):  # type: ignore[no-untyped-def]
    config = builtin_config()
    goal = await supervisor.screen(
        ResearchGoal(text="Explain stress-induced nutrient uptake"), config
    )
    assert goal.safety_verdict == SafetyVerdict.ALLOWED
    run = await supervisor.plan_run(
        goal,
        config,
        Budget(**budget) if budget else Budget(max_iterations=1),
        concurrency=4,
        hypotheses_per_iteration=12,
    )
    assert run.status == RunStatus.DRAFT
    assert len(run.config.evaluation_criteria) == 3
    return await supervisor.execute(run.id)


async def test_run_produces_ranked_hypotheses(memory: SQLiteMemory, supervisor: Supervisor) -> None:
    run = await run_once(memory, supervisor)
    assert run.status == RunStatus.COMPLETED
    assert run.stop_reason == StopReason.MAX_ITERATIONS

    ranked = [
        h for h in memory.list(Hypothesis, run_id=run.id) if h.status == HypothesisStatus.RANKED
    ]
    assert len(ranked) >= 10, "SC-001: at least 10 ranked hypotheses"
    reviews = memory.list(Review, run_id=run.id)
    matches = memory.list(TournamentMatch, run_id=run.id)
    for h in ranked:
        assert [r for r in reviews if r.hypothesis_id == h.id], "every hypothesis is reviewed"
        assert h.matches_played >= 3, "SC-001: at least 3 matches each"
        assert h.elo is not None
    assert len(matches) >= 15

    # Ratings move and the leaderboard is ordered.
    assert len({round(h.elo or 0, 3) for h in ranked}) > 1
    by_elo = sorted(ranked, key=lambda h: -(h.elo or 0))
    assert by_elo[0].elo is not None and by_elo[0].elo > by_elo[-1].elo  # type: ignore[operator]


async def test_provenance_and_citations_are_traceable(
    memory: SQLiteMemory, supervisor: Supervisor
) -> None:
    run = await run_once(memory, supervisor)
    sources = {s.id for s in memory.list(SourceRecord, run_id=run.id)}
    assert sources
    hypotheses = memory.list(Hypothesis, run_id=run.id)
    for h in hypotheses:
        p = h.provenance
        # SC-002: producing agent, method, model and prompt version are all recorded.
        assert p.agent is not None and p.method and p.model_profile and p.provider
        assert p.prompt_version and p.task_id
        # FR-020: only retrieved sources are cited; the invented URL is dropped.
        assert set(h.citations) <= sources
        assert all(not c.startswith("https://invented") for c in h.citations)
    assert any(h.citations for h in hypotheses), "grounded hypotheses keep their citations"

    calls = memory.list(ModelCallRecord, run_id=run.id)
    assert len(calls) >= len(hypotheses)
    for call in calls:
        assert call.model_profile and call.provider and call.model
        assert call.input_tokens > 0 and call.structured_output_mode == "native"
    assert run.usage.tokens == sum(
        c.input_tokens + c.output_tokens + c.cache_read_tokens for c in calls
    )
    assert run.usage.cost_usd > 0  # Claude pricing is known


async def test_refused_goal_queues_no_work(memory: SQLiteMemory) -> None:
    config = builtin_config()
    profiles = config.profiles

    def refusing(profile: ModelProfile) -> FakeModelProvider:
        from co_scientist.providers.fake import RecordedResponse, Recording

        return FakeModelProvider(
            profile,
            [
                Recording(
                    match="safety screening agent",
                    responses=[
                        RecordedResponse(
                            json={"allowed": False, "reason": "Potential for serious harm."}
                        )
                    ],
                )
            ],
        )

    supervisor = Supervisor(memory, ProviderRegistry(profiles, factory=refusing))
    goal = await supervisor.screen(ResearchGoal(text="A disallowed goal"), config)
    assert goal.safety_verdict == SafetyVerdict.REFUSED
    with pytest.raises(GoalRefusedError):
        await supervisor.plan_run(goal, config, Budget(max_iterations=1))
    assert memory.list(Hypothesis) == []
