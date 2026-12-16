"""User Story 4: live status, the audit trail, and a clean budget stop (FR-022, SC-005)."""

from __future__ import annotations

from co_scientist.config import parse_config
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.goal import ResearchGoal
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus
from co_scientist.models.run import Budget, RunStatus, StopReason
from co_scientist.models.telemetry import AgentTask, ModelCallRecord, TaskStatus
from co_scientist.models.tournament import MetaReview
from co_scientist.providers.registry import ProviderRegistry
from co_scientist.supervisor.supervisor import Supervisor
from tests.fixtures.scripted import ScriptedScientist
from tests.fixtures.stub_servers import stub_server


def app_for(url: str):  # type: ignore[no-untyped-def]
    return parse_config(
        {
            "models": {
                "opus": {
                    "provider": "anthropic",
                    "model": "claude-opus-5-5",
                    "base_url": url,
                    "pricing": {"input_per_mtok": 4.0, "output_per_mtok": 20.0},
                }
            },
            "agents": {"default": "opus"},
            "literature": {"source": "builtin"},
        },
        "us4.toml",
    )


async def test_every_call_is_audited_and_costed(memory: SQLiteMemory) -> None:
    scientist = ScriptedScientist()
    with stub_server(scientist, "anthropic") as server:
        app = app_for(server.url)
        supervisor = Supervisor(memory, ProviderRegistry(app.profiles), seed=4)
        goal = await supervisor.screen(ResearchGoal(text="Explain nutrient uptake"), app)
        run = await supervisor.plan_run(
            goal, app, Budget(max_iterations=1), concurrency=2, hypotheses_per_iteration=4
        )
        run = await supervisor.execute(run.id)

    calls = memory.list(ModelCallRecord, run_id=run.id)
    assert calls
    tasks = {t.id: t for t in memory.list(AgentTask, run_id=run.id)}
    for call in calls:
        # FR-022: agent, model, endpoint, tokens, duration and cost on every call.
        assert call.agent and call.model_profile == "opus" and call.model
        assert call.provider == "anthropic"
        assert call.endpoint_host in ("127.0.0.1", "localhost")
        assert call.input_tokens > 0 and call.output_tokens > 0
        assert call.estimated_cost_usd is not None and call.estimated_cost_usd > 0
        assert call.stop_reason
        assert call.task_id is None or call.task_id in tasks

    # Usage adds up to the audit trail, and no credential is stored.
    assert run.usage.tokens == sum(
        c.input_tokens + c.output_tokens + c.cache_read_tokens for c in calls
    )
    assert run.usage.cost_usd > 0
    assert run.usage.cost_unknown_calls == 0
    dumped = "\n".join(c.model_dump_json() for c in calls)
    assert "api_key" not in dumped and "Bearer" not in dumped

    # Every finished task is accounted for, per agent.
    per_agent: dict[str, int] = {}
    for task in tasks.values():
        assert task.status in (TaskStatus.DONE, TaskStatus.QUEUED, TaskStatus.FAILED)
        per_agent[task.agent.value] = per_agent.get(task.agent.value, 0) + 1
    assert {"generation", "reflection", "ranking"} <= set(per_agent)


async def test_budget_stop_is_clean_and_reported(memory: SQLiteMemory) -> None:
    """Acceptance scenario 2: a spent budget stops the run, which still writes its overview."""
    scientist = ScriptedScientist()
    with stub_server(scientist, "anthropic") as server:
        app = app_for(server.url)
        supervisor = Supervisor(memory, ProviderRegistry(app.profiles), seed=4)
        goal = await supervisor.screen(ResearchGoal(text="Explain nutrient uptake"), app)
        # Above the per-task estimate, so work starts, but far less than a full iteration.
        run = await supervisor.plan_run(
            goal,
            app,
            Budget(max_tokens=12_000, max_iterations=5),
            concurrency=1,
            hypotheses_per_iteration=10,
        )
        run = await supervisor.execute(run.id)

    assert run.status == RunStatus.STOPPED
    assert run.stop_reason == StopReason.BUDGET
    # Either the limit was reached or the next task no longer fitted; both report the budget.
    assert run.status_message and "budget" in run.status_message

    # SC-005: it stops at the limit rather than running far past it.
    assert run.usage.tokens > 0
    assert run.usage.tokens < 12_000 * 1.5

    # Nothing is left running, so the run can be resumed or inspected.
    tasks = memory.list(AgentTask, run_id=run.id)
    assert not [t for t in tasks if t.status == TaskStatus.RUNNING]

    # If anything was ranked, the run still ends with an overview (FR-012, FR-014).
    ranked = [
        h for h in memory.list(Hypothesis, run_id=run.id) if h.status == HypothesisStatus.RANKED
    ]
    if ranked:
        overviews = [m for m in memory.list(MetaReview, run_id=run.id) if m.kind == "overview"]
        assert overviews, "a budget stop still produces the overview"


async def test_a_budget_below_one_task_stops_before_spending(memory: SQLiteMemory) -> None:
    """A budget smaller than one task's estimate starts no work at all, and says so."""
    with stub_server(ScriptedScientist(), "anthropic") as server:
        app = app_for(server.url)
        supervisor = Supervisor(memory, ProviderRegistry(app.profiles), seed=4)
        goal = await supervisor.screen(ResearchGoal(text="Explain nutrient uptake"), app)
        run = await supervisor.plan_run(
            goal, app, Budget(max_tokens=10), concurrency=1, hypotheses_per_iteration=4
        )
        run = await supervisor.execute(run.id)

    assert run.status == RunStatus.STOPPED
    assert run.stop_reason == StopReason.BUDGET
    assert run.status_message == "remaining budget is too small for the next task"
    assert run.usage.tokens == 0, "no model call is made when none can be afforded"
    assert not memory.list(ModelCallRecord, run_id=run.id)
