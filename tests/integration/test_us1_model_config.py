"""Per-agent models across providers, and a fully on-premises run (FR-023 to FR-026, SC-008)."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

import pytest

from co_scientist.config import parse_config
from co_scientist.literature import build_verifier
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus
from co_scientist.models.run import Budget, RunStatus
from co_scientist.models.telemetry import ModelCallRecord, SourceKind, SourceRecord
from co_scientist.providers.registry import ProviderRegistry
from co_scientist.supervisor.supervisor import Supervisor
from tests.fixtures.scripted import ScriptedScientist
from tests.fixtures.stub_servers import stub_server

PAPER = """Stress-induced nutrient uptake in plants depends on membrane transporters.
Prior work shows transporter abundance rises under drought, but the regulation of
membrane transport during combined stress is unresolved.
"""


async def execute(memory: SQLiteMemory, app, **kwargs: object):  # type: ignore[no-untyped-def]
    supervisor = Supervisor(memory, ProviderRegistry(app.profiles), seed=3)
    goal = await supervisor.screen(ResearchGoal(text="Explain stress-induced nutrient uptake"), app)
    run = await supervisor.plan_run(
        goal, app, Budget(max_iterations=1), concurrency=2, hypotheses_per_iteration=4, **kwargs
    )
    run = await supervisor.execute(run.id)
    return run, supervisor


async def test_agents_split_across_two_providers(memory: SQLiteMemory) -> None:
    claude = ScriptedScientist()
    local = ScriptedScientist()
    with stub_server(claude, "anthropic") as hosted, stub_server(local, "openai") as onprem:
        app = parse_config(
            {
                "models": {
                    "opus": {
                        "provider": "anthropic",
                        "model": "claude-opus-5-5",
                        "base_url": hosted.url,
                    },
                    "local-llama": {
                        "provider": "openai_compatible",
                        "model": "llama-3.3-70b",
                        "base_url": onprem.url + "/v1",
                        "capabilities": {
                            "structured_output": "native_json_schema",
                            "context_window": 131072,
                        },
                    },
                },
                "agents": {"default": "opus", "ranking": {"model": "local-llama", "effort": "low"}},
                "literature": {"source": "builtin"},
            },
            "mixed.toml",
        )
        run, _ = await execute(memory, app)

    assert run.status == RunStatus.COMPLETED
    calls = memory.list(ModelCallRecord, run_id=run.id)
    by_agent = {a: {c.model_profile for c in calls if c.agent == a} for a in AgentName}
    assert by_agent[AgentName.GENERATION] == {"opus"}
    assert by_agent[AgentName.RANKING] == {"local-llama"}
    assert "ranking" in local.calls and "ranking" not in claude.calls
    assert "generation" in claude.calls
    # Cost is known for Claude and unknown for the local model.
    local_calls = [c for c in calls if c.model_profile == "local-llama"]
    assert local_calls and all(c.estimated_cost_usd is None for c in local_calls)
    assert all(c.estimated_cost_usd is not None for c in calls if c.model_profile == "opus")
    assert run.usage.cost_unknown_calls == len(local_calls)
    # The hypotheses are provenance-tagged with the model that made them.
    hyps = memory.list(Hypothesis, run_id=run.id)
    assert {h.provenance.provider for h in hyps} == {"anthropic"}


async def test_fully_on_premises_run_stays_local(memory: SQLiteMemory, tmp_path: Path) -> None:
    corpus = tmp_path / "papers"
    corpus.mkdir()
    (corpus / "uptake.txt").write_text(PAPER)
    scientist = ScriptedScientist()
    with stub_server(scientist, "openai") as onprem:
        app = parse_config(
            {
                "models": {
                    "local-llama": {
                        "provider": "openai_compatible",
                        "model": "llama-3.3-70b",
                        "base_url": onprem.url + "/v1",
                        "capabilities": {
                            "structured_output": "native_json_schema",
                            "context_window": 131072,
                        },
                    }
                },
                "agents": {"default": "local-llama"},
                "literature": {
                    "source": "local_corpus",
                    "corpus_dir": str(corpus),
                    "fallback": "local_corpus",
                },
            },
            "on-prem.toml",
        )
        run, _ = await execute(memory, app)
        allowed_host = urlparse(onprem.url).hostname

    assert run.status == RunStatus.COMPLETED
    ranked = [
        h for h in memory.list(Hypothesis, run_id=run.id) if h.status == HypothesisStatus.RANKED
    ]
    assert ranked
    calls = memory.list(ModelCallRecord, run_id=run.id)
    assert calls and {c.endpoint_host for c in calls} == {allowed_host}, "SC-008: no outside calls"
    sources = memory.list(SourceRecord, run_id=run.id)
    assert sources and all(s.url.startswith("file://") for s in sources)
    assert all(set(h.citations) <= {s.id for s in sources} for h in ranked)
    # specs/007 SC-006: local documents, and no DOI checker that could reach Crossref.
    assert all(s.kind == SourceKind.LOCAL for s in sources)
    assert build_verifier(run.config.literature_source) is None


async def test_model_without_tool_calling_uses_retrieve_then_generate(
    memory: SQLiteMemory, tmp_path: Path
) -> None:
    corpus = tmp_path / "papers"
    corpus.mkdir()
    (corpus / "uptake.txt").write_text(PAPER)
    scientist = ScriptedScientist(use_literature_tool=False)
    with stub_server(scientist, "openai") as onprem:
        app = parse_config(
            {
                "models": {
                    "small": {
                        "provider": "openai_compatible",
                        "model": "small",
                        "base_url": onprem.url + "/v1",
                        "capabilities": {
                            "tool_calling": False,
                            "structured_output": "none",
                            "context_window": 16000,
                        },
                    }
                },
                "agents": {"default": "small"},
                "literature": {
                    "source": "local_corpus",
                    "corpus_dir": str(corpus),
                    "fallback": "local_corpus",
                },
            },
            "tiny.toml",
        )
        run, _ = await execute(memory, app)

    assert run.status == RunStatus.COMPLETED
    # No tool calls were offered, and sources were put into the prompt instead.
    generation_requests = [
        r for r in onprem.requests if "generation agent" in str(r["body"].get("messages", ""))
    ]
    assert generation_requests
    assert all("tools" not in r["body"] for r in generation_requests)
    assert any("Sources retrieved for you" in str(r["body"]) for r in generation_requests)
    # Prompted JSON mode was used, and the output still validated.
    calls = memory.list(ModelCallRecord, run_id=run.id)
    assert {c.structured_output_mode for c in calls} == {"prompted"}
    assert memory.list(Hypothesis, run_id=run.id)
    # Debates are downgraded because the context window is small.
    from co_scientist.models.tournament import MatchFormat, TournamentMatch

    matches = memory.list(TournamentMatch, run_id=run.id)
    assert matches and all(m.format == MatchFormat.SINGLE_TURN for m in matches)


async def test_capability_gap_refuses_before_any_work(memory: SQLiteMemory) -> None:
    from co_scientist.providers.registry import CapabilityError

    app = parse_config(
        {
            "models": {
                "local": {
                    "provider": "openai_compatible",
                    "model": "x",
                    "base_url": "http://127.0.0.1:9/v1",
                }
            },
            "agents": {"default": "local"},
            "literature": {"source": "builtin", "fallback": "none"},
        },
        "bad.toml",
    )
    goal = ResearchGoal(text="g")
    goal.safety_verdict = goal.safety_verdict.__class__.ALLOWED
    memory.put(goal)
    supervisor = Supervisor(memory, ProviderRegistry(app.profiles))
    with pytest.raises(CapabilityError, match="built-in web search"):
        await supervisor.plan_run(goal, app, Budget(max_iterations=1))
    assert memory.list(Hypothesis) == []


@pytest.mark.parametrize("name", ["mixed.toml", "on-prem.toml", "vertex-eu.toml"])
def test_shipped_example_configs_plan_every_agent(name: str) -> None:
    """specs/002 T027: every agent can run on each shipped example, with fallbacks."""
    from co_scientist.config import load_config
    from co_scientist.models.run import Budget as _Budget
    from co_scientist.providers.region_policy import policy_problems
    from co_scientist.providers.registry import check_capabilities
    from co_scientist.supervisor.supervisor import run_configuration

    path = Path(__file__).parents[2] / "examples" / "config" / name
    app = load_config(path)
    config = run_configuration(ResearchGoal(text="g"), app, _Budget(max_iterations=1))
    check_capabilities(config, app.region_policy)
    assert policy_problems(app.profiles, app.region_policy) == []
