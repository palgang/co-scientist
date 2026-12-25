"""`run start --budget-cost` against specs/010 contracts/cli.md."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName
from co_scientist.models.run import BudgetRaise, Run, RunStatus, StopReason
from co_scientist.models.telemetry import AgentTask, TaskStatus
from co_scientist.supervisor.supervisor import Supervisor
from tests.contract.test_cli_us3 import fake_providers, invoke, parse, planned_run

__all__ = ["fake_providers"]
pytestmark = pytest.mark.usefixtures("fake_providers")
LIMIT = 0.5


def workspace(tmp_path: Path) -> SQLiteMemory:
    [db] = (tmp_path / "ws").glob("*.db")
    return SQLiteMemory(db)


def stopped_run(tmp_path: Path) -> str:
    goal = parse(invoke(tmp_path, "goal", "new", "Explain stress-induced nutrient uptake"))
    options = ["--budget-cost", str(LIMIT), "--max-iterations", "50", "--hypotheses", "4"]
    run = parse(invoke(tmp_path, "run", "plan", goal["goal_id"], *options))
    stopped = parse(invoke(tmp_path, "run", "start", run["id"]))
    assert (stopped["status"], stopped["stop_reason"]) == ("stopped", "budget")
    return str(run["id"])


def start(tmp_path: Path, run_id: str, *options: str) -> Any:
    return invoke(tmp_path, "run", "start", run_id, *options, json_output=False)


def test_a_higher_limit_continues_the_run_and_is_recorded(tmp_path: Path) -> None:
    run_id = stopped_run(tmp_path)
    run = parse(invoke(tmp_path, "run", "start", run_id, "--budget-cost", "1.5"))
    assert run["config"]["budget"]["max_cost_usd"] == 1.5
    assert run["config"]["budget"]["max_iterations"] == 50
    assert LIMIT * 1.05 < run["usage"]["cost_usd"] <= 1.5 * 1.05
    [raised] = parse(invoke(tmp_path, "status", run_id))["budget_raises"]
    assert (raised["previous_usd"], raised["new_usd"], raised["by"]) == (LIMIT, 1.5, "scientist")
    shown = invoke(tmp_path, "status", run_id, json_output=False).output
    assert "cost limit raised from 0.50 to 1.50 USD by scientist" in shown


def test_refusals_match_the_api_and_leave_the_run_unchanged(tmp_path: Path) -> None:
    run_id = stopped_run(tmp_path)
    memory = workspace(tmp_path)
    before = memory.get(Run, run_id)
    for options, says in [
        ([], "give a higher cost limit"),
        (["--budget-cost", "0"], "above 0"),
        (["--budget-cost", "-1"], "above 0"),
        (["--budget-cost", "nan"], "must be a number"),
        (["--budget-cost", "0.5"], "current limit of 0.50 USD"),
    ]:
        result = start(tmp_path, run_id, *options)
        assert result.exit_code == 3, result.output
        assert says in " ".join(result.output.split())
    assert "--budget-cost" in start(tmp_path, run_id).output, "names the option to use"
    assert memory.get(Run, run_id) == before
    assert memory.list(BudgetRaise) == []


def test_a_draft_refuses_a_new_limit(tmp_path: Path) -> None:
    run_id = planned_run(tmp_path)
    result = start(tmp_path, run_id, "--budget-cost", "5")
    assert result.exit_code == 3
    assert "run edit" in result.output
    assert workspace(tmp_path).get(Run, run_id).status == RunStatus.DRAFT


def test_an_unknown_run_is_a_user_error(tmp_path: Path) -> None:
    assert start(tmp_path, "run_missing", "--budget-cost", "5").exit_code == 1


def test_a_raise_whose_run_did_not_start_is_not_asked_for_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id = stopped_run(tmp_path)

    async def lost(self: Supervisor, run_id: str) -> Run:
        raise RuntimeError("the process ended")

    with monkeypatch.context() as patch:
        patch.setattr(Supervisor, "execute", lost)
        assert start(tmp_path, run_id, "--budget-cost", "1.5").exit_code != 0
    run = json.loads(invoke(tmp_path, "run", "start", run_id).output)
    assert run["stop_reason"] == StopReason.BUDGET.value
    assert run["usage"]["cost_usd"] > LIMIT * 1.05
    assert len(workspace(tmp_path).list(BudgetRaise)) == 1


def test_status_says_why_tasks_failed(tmp_path: Path) -> None:
    run_id = stopped_run(tmp_path)
    memory = workspace(tmp_path)
    for _ in range(2):
        memory.put(
            AgentTask(
                run_id=run_id,
                agent=AgentName.EVOLUTION,
                status=TaskStatus.FAILED,
                error="ProviderError: [quota] is used up",
            )
        )
    memory.close()
    shown = " ".join(invoke(tmp_path, "status", run_id, json_output=False).output.split())
    assert "2 evolution failed: ProviderError: [quota] is used up" in shown
    failures = parse(invoke(tmp_path, "status", run_id))["task_failures"]
    assert {k: v for k, v in failures[-1].items() if k != "reason"} == {
        "agent": "evolution",
        "kind": None,
        "count": 2,
    }
