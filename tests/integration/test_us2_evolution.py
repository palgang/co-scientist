"""User Story 2 end to end: three iterations of generate, cluster, evolve, rank and meta-review
(FR-006, FR-008 to FR-012, FR-014, SC-003)."""

from __future__ import annotations

import json
from pathlib import Path

from co_scientist import export
from co_scientist.config import parse_config
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus
from co_scientist.models.review import Review, ReviewKind
from co_scientist.models.run import Budget, RunStatus, StopReason
from co_scientist.models.telemetry import ModelCallRecord
from co_scientist.models.tournament import Cluster, MetaReview, TournamentMatch
from co_scientist.providers.registry import ProviderRegistry
from co_scientist.supervisor.supervisor import Supervisor
from tests.fixtures.scripted import ScriptedScientist
from tests.fixtures.stub_servers import stub_server

FEEDBACK_TEXT = "Prefer mechanisms with a direct assay."


async def three_iterations(memory: SQLiteMemory, scientist: ScriptedScientist):  # type: ignore[no-untyped-def]
    with stub_server(scientist, "anthropic") as server:
        app = parse_config(
            {
                "models": {
                    "opus": {
                        "provider": "anthropic",
                        "model": "claude-opus-5-5",
                        "base_url": server.url,
                    }
                },
                "agents": {"default": "opus"},
                "literature": {"source": "builtin"},
            },
            "us2.toml",
        )
        supervisor = Supervisor(memory, ProviderRegistry(app.profiles), seed=11)
        goal = await supervisor.screen(
            ResearchGoal(text="Explain stress-induced nutrient uptake"), app
        )
        run = await supervisor.plan_run(
            goal, app, Budget(max_iterations=3), concurrency=3, hypotheses_per_iteration=4
        )
        return await supervisor.execute(run.id)


async def test_three_iterations_evolve_cluster_and_review(memory: SQLiteMemory) -> None:
    scientist = ScriptedScientist()
    run = await three_iterations(memory, scientist)

    assert run.status == RunStatus.COMPLETED
    assert run.stop_reason == StopReason.MAX_ITERATIONS
    assert run.iteration == 3

    hyps = memory.list(Hypothesis, run_id=run.id)
    by_id = {h.id: h for h in hyps}

    # Evolution: new hypotheses with recorded parents and strategies (FR-010).
    evolved = [h for h in hyps if h.provenance.method.startswith("evolve:")]
    assert len(evolved) >= 3
    strategies = {h.provenance.method for h in evolved}
    assert len(strategies) >= 2
    for h in evolved:
        assert h.provenance.parent_ids
        assert all(p in by_id for p in h.provenance.parent_ids)
    # Evolved hypotheses are reviewed and compete in the tournament like any other.
    reviews = memory.list(Review, run_id=run.id)
    reviewed = {r.hypothesis_id for r in reviews}
    assert all(h.id in reviewed for h in evolved)
    matches = memory.list(TournamentMatch, run_id=run.id)
    played = {i for m in matches for i in (m.a_id, m.b_id)}
    assert any(h.id in played for h in evolved)

    # Proximity: every ranked hypothesis belongs to a labelled cluster (FR-009).
    clusters = memory.list(Cluster, run_id=run.id)
    assert clusters
    assert any(c.label for c in clusters)
    ranked = [h for h in hyps if h.status == HypothesisStatus.RANKED]
    assert ranked and all(h.cluster_id for h in ranked)

    # Deep verification of the leaders (FR-006).
    deep = [r for r in reviews if r.kind == ReviewKind.DEEP_VERIFICATION]
    assert deep
    assert all(r.iteration is not None for r in deep)
    per_iteration = [(r.iteration, r.hypothesis_id) for r in deep]
    assert len(set(per_iteration)) == len(per_iteration), "each leader is verified once a round"
    assert len({r.iteration for r in deep}) > 1, "leaders are re-verified in later iterations"

    # Meta-review: one feedback per iteration, fed into later prompts, and an overview.
    metas = memory.list(MetaReview, run_id=run.id)
    feedback = [m for m in metas if m.kind == "feedback"]
    assert sorted(m.iteration for m in feedback) == [0, 1, 2]
    later_prompts = [
        system for agent, system in scientist.prompts if agent in ("generation", "evolution")
    ]
    assert any(FEEDBACK_TEXT in system for system in later_prompts), "feedback is injected"
    overviews = [m for m in metas if m.kind == "overview"]
    assert len(overviews) == 1
    directions = overviews[0].directions
    assert directions
    assert all(hid in by_id for d in directions for hid in d.hypothesis_ids), (
        "unknown hypothesis ids are dropped from directions"
    )


async def test_export_markdown_and_json(memory: SQLiteMemory, tmp_path: Path) -> None:
    run = await three_iterations(memory, ScriptedScientist())
    data = export.collect(memory, run.id)

    markdown = export.to_markdown(data)
    assert "Unverified hypotheses" in markdown
    assert "## Research overview" in markdown
    assert "Scripted research overview." in markdown
    assert "## Ranked hypotheses" in markdown
    assert markdown.count("· unverified") == len(data.ranked)
    assert "Evolved from" in markdown

    payload = json.loads(export.to_json(data))
    assert payload["overview"]["content"] == "Scripted research overview."
    assert [h["rank"] for h in payload["hypotheses"]] == list(range(1, len(data.ranked) + 1))
    assert all(h["verified"] is False for h in payload["hypotheses"])
    elos = [h["elo"] for h in payload["hypotheses"]]
    assert elos == sorted(elos, reverse=True)


async def test_model_judged_similarity_is_used_and_metered(memory: SQLiteMemory) -> None:
    """The third similarity backend: the Proximity agent's own model scores the pairs.

    Unlike the embedding backend, its calls go through the agent's recorded caller, so they are
    audited and counted against the budget like any other model call (FR-022).
    """
    scientist = ScriptedScientist()
    with stub_server(scientist, "anthropic") as server:
        app = parse_config(
            {
                "models": {
                    "opus": {
                        "provider": "anthropic",
                        "model": "claude-opus-5-5",
                        "base_url": server.url,
                    }
                },
                "agents": {"default": "opus", "similarity": "model_judged"},
                "literature": {"source": "builtin"},
            },
            "model-judged.toml",
        )
        supervisor = Supervisor(memory, ProviderRegistry(app.profiles), seed=11)
        goal = await supervisor.screen(ResearchGoal(text="Explain nutrient uptake"), app)
        run = await supervisor.plan_run(
            goal, app, Budget(max_iterations=1), concurrency=2, hypotheses_per_iteration=3
        )
        run = await supervisor.execute(run.id)

    assert run.status == RunStatus.COMPLETED
    clusters = memory.list(Cluster, run_id=run.id)
    assert clusters, "the proximity agent produced no clusters"

    scoring = [p for a, p in scientist.prompts if a == "proximity" and "Score every pair" in p]
    assert scoring, "the model was never asked to score the pairs"
    assert "Explain nutrient uptake" in scoring[0]

    calls = memory.list(ModelCallRecord, run_id=run.id)
    judged = [c for c in calls if c.agent == AgentName.PROXIMITY]
    labelling = [p for a, p in scientist.prompts if a == "proximity" and "Group 0:" in p]
    # Every scoring call is recorded, alongside the labelling calls, so similarity shows up in
    # `status` and is counted against the budget.
    assert len(judged) == len(scoring) + len(labelling)
    assert all(c.error is None for c in judged)
    assert run.usage.tokens > 0
