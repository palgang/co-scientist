"""A run over gateway profiles records where each call was processed (specs/002 T023)."""

from __future__ import annotations

import json

from co_scientist.config import parse_config
from co_scientist.export import collect, non_eu_processing, to_json, to_markdown
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal
from co_scientist.models.hypothesis import Hypothesis
from co_scientist.models.run import Budget, RunStatus
from co_scientist.models.telemetry import ModelCallRecord
from co_scientist.providers.fake import FakeModelProvider
from co_scientist.providers.registry import ProviderRegistry
from co_scientist.supervisor.supervisor import Supervisor
from tests.conftest import FIXTURES

RECORDINGS = FIXTURES / "recordings" / "us1" / "recordings.json"

CAPS = {"structured_output": "native_json_schema", "builtin_web_search": True}


def app_config(generation_region: str, allow: bool):  # type: ignore[no-untyped-def]
    policy: dict = {"mode": "eu"}  # type: ignore[type-arg]
    if allow:
        policy["allow"] = [
            {"model": "google/gemini-2.5-flash", "location": generation_region, "reason": "test"}
        ]
    return parse_config(
        {
            "models": {
                "opus": {
                    "provider": "anthropic",
                    "platform": "vertex",
                    "project_id": "p",
                    "region": "eu",
                    "model": "claude-opus-5-5",
                },
                "flash": {
                    "provider": "openai_compatible",
                    "platform": "vertex",
                    "project_id": "p",
                    "region": generation_region,
                    "model": "google/gemini-2.5-flash",
                    "capabilities": CAPS,
                },
            },
            "agents": {"default": "opus", "generation": "flash"},
            "region_policy": policy,
        },
        "t.toml",
    )


async def run(memory: SQLiteMemory, app) -> str:  # type: ignore[no-untyped-def]
    registry = ProviderRegistry(
        app.profiles,
        factory=lambda profile: FakeModelProvider.from_file(profile, RECORDINGS),
        region_policy=app.region_policy,
    )
    supervisor = Supervisor(memory, registry, seed=7)
    goal = await supervisor.screen(ResearchGoal(text="Explain stress-induced nutrient uptake"), app)
    planned = await supervisor.plan_run(
        goal, app, Budget(max_iterations=1), concurrency=4, hypotheses_per_iteration=12
    )
    done = await supervisor.execute(planned.id)
    assert done.status == RunStatus.COMPLETED
    return done.id


async def test_allow_listed_non_eu_route_is_recorded_and_exported(memory: SQLiteMemory) -> None:
    run_id = await run(memory, app_config("us-central1", allow=True))
    calls = memory.list(ModelCallRecord, run_id=run_id)
    assert calls and all(c.location for c in calls)
    generation = [c for c in calls if c.agent == AgentName.GENERATION]
    assert generation and all(
        c.region_class == "non_eu" and c.location == "us-central1" for c in generation
    )
    others = [c for c in calls if c.agent != AgentName.GENERATION]
    assert others and all(c.region_class == "eu" and c.location == "eu" for c in others)

    generated = [
        h
        for h in memory.list(Hypothesis, run_id=run_id)
        if h.provenance.agent == AgentName.GENERATION
    ]
    assert generated and all(
        h.provenance.location == "us-central1" and h.provenance.region_class == "non_eu"
        for h in generated
    )

    summary = non_eu_processing(calls)
    assert summary == [
        {"model": "google/gemini-2.5-flash", "location": "us-central1", "calls": len(generation)}
    ]
    data = collect(memory, run_id)
    exported = json.loads(to_json(data))
    assert exported["non_eu_processing"] == summary
    assert "Non-EU processing" in to_markdown(data)


async def test_eu_only_run_reports_no_non_eu_processing(memory: SQLiteMemory) -> None:
    run_id = await run(memory, app_config("europe-west4", allow=False))
    data = collect(memory, run_id)
    assert json.loads(to_json(data))["non_eu_processing"] == []
    assert "Non-EU processing" not in to_markdown(data)
