"""Resuming with a new cost limit against specs/010 contracts/api.md."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from co_scientist.hosted.records import HostedState, MonthSpend
from co_scientist.models.run import Run
from tests.contract.test_hosted_api import ADMIN, ANN, BOB, Env

LIMIT = 0.5


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


async def stopped(env: Env, **budget: Any) -> str:
    """A run whose worker stopped it on its budget."""
    run_id = env.start(budget={"max_cost_usd": LIMIT, "max_iterations": 50, **budget})["id"]
    meta = await env.work(run_id)
    assert meta.state == HostedState.STOPPED, meta.status_message
    env.launcher.launched.clear()
    return str(run_id)


def resume(env: Env, run_id: str, user: str = ANN, **body: Any) -> Any:
    path, headers = f"/api/runs/{run_id}/resume", {"x-test-user": user}
    if "content" in body:
        headers["content-type"] = "application/json"
    return env.client.request("POST", path, headers=headers, **body)


def audited(env: Env) -> list[Any]:
    entries = [env.team.store.get(k) for k in env.team.store.list("team/audit/")]
    return [e.data for e in entries if e is not None and b'"run.resume"' in e.data]


async def test_a_new_limit_is_offered_applied_and_recorded(env: Env) -> None:
    run_id = await stopped(env)
    offered = env.call("GET", f"/api/runs/{run_id}").json()["cost_raise"]
    assert offered["limit_usd"] == LIMIT and offered["required"] is True
    assert 0 < offered["used_usd"] <= LIMIT * 1.05

    response = resume(env, run_id, json={"max_cost_usd": 1.5})
    assert response.status_code == 202, response.text
    meta = response.json()
    assert meta["state"] == "queued"
    assert meta["budget"]["max_cost_usd"] == 1.5
    assert meta["budget"]["max_iterations"] == 50, "the other limits stay"
    [raised] = meta["budget_raises"]
    assert (raised["previous_usd"], raised["new_usd"], raised["by"]) == (LIMIT, 1.5, ANN)
    assert raised["created_at"]
    assert env.launcher.launched == [run_id]
    [entry] = audited(env)
    assert b'"max_cost_usd":[0.5,1.5]' in entry
    assert env.call("GET", f"/api/runs/{run_id}").json()["cost_raise"] is None, "already resumed"

    worked = await env.work(run_id)
    assert worked.spend_usd > LIMIT * 1.05
    again = env.call("GET", f"/api/runs/{run_id}").json()
    cost = next(b for b in again["status"]["budget"] if b["limit"] == "cost (USD)")
    assert cost["total"] == "1.50"
    [shown] = again["status"]["budget_raises"]
    assert (shown["previous_usd"], shown["new_usd"], shown["by"]) == (LIMIT, 1.5, ANN)
    assert again["cost_raise"]["limit_usd"] == 1.5, "it can be raised again"


async def test_refusals_leave_the_run_unchanged(env: Env) -> None:
    run_id = await stopped(env)
    before = env.team.get_run(run_id)
    cases: list[tuple[dict[str, Any], int, str]] = [
        ({}, 422, "cost_limit_required"),
        ({"json": {}}, 422, "cost_limit_required"),
        ({"json": {"max_cost_usd": None}}, 422, "cost_limit_required"),
        ({"json": {"max_cost_usd": 0}}, 422, "invalid_cost_limit"),
        ({"json": {"max_cost_usd": -5}}, 422, "invalid_cost_limit"),
        ({"json": {"max_cost_usd": LIMIT}}, 422, "invalid_cost_limit"),
        ({"content": '{"max_cost_usd": NaN}'}, 422, "invalid_cost_limit"),
        ({"content": '{"max_cost_usd": 1e999}'}, 422, "invalid_cost_limit"),
        ({"json": {"max_cost_usd": "lots"}}, 422, "invalid_body"),
        ({"json": {"max_tokens": 5}}, 422, "invalid_body"),
    ]
    for body, status, code in cases:
        response = resume(env, run_id, **body)
        assert (response.status_code, response.json()["error"]) == (status, code), body
        assert response.json()["message"]
    refused = resume(env, run_id, BOB, json={"max_cost_usd": 5})
    assert refused.status_code == 403
    assert env.team.get_run(run_id) == before
    assert env.launcher.launched == [] and audited(env) == []
    assert resume(env, run_id, ADMIN, json={"max_cost_usd": 5}).status_code == 202


async def test_a_refused_resume_does_not_raise_the_limit(env: Env) -> None:
    run_id = await stopped(env)
    before = env.team.get_run(run_id)
    month = env.team.month_spend().month
    env.team.write_spend("hr_other", MonthSpend(month=month, cost_usd=50.0))
    response = resume(env, run_id, json={"max_cost_usd": 5})
    assert response.json()["error"] == "team_cap_reached"
    assert env.team.get_run(run_id) == before


async def test_only_one_of_two_resumes_raises_the_limit(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id = await stopped(env)
    update, raced = env.team.update_run, False

    def overtaken(target: str, change: Any) -> Any:
        nonlocal raced
        if not raced:
            raced = True
            assert resume(env, run_id, ADMIN, json={"max_cost_usd": 2}).status_code == 202
        return update(target, change)

    monkeypatch.setattr(env.team, "update_run", overtaken)
    late = resume(env, run_id, json={"max_cost_usd": 3})
    assert (late.status_code, late.json()["error"]) == (409, "not_resumable")
    meta = env.team.get_run(run_id)
    assert [r.new_usd for r in meta.budget_raises] == [2.0]
    assert meta.budget.max_cost_usd == 2.0
    assert env.launcher.launched == [run_id] and len(audited(env)) == 1


# Other resumes are unchanged (US4) ----------------------------------------------------
def resumes_only_without_a_limit(env: Env, run_id: str, says: str) -> None:
    assert env.call("GET", f"/api/runs/{run_id}").json()["cost_raise"] is None
    before = env.team.get_run(run_id)
    refused = resume(env, run_id, json={"max_cost_usd": 50})
    assert (refused.status_code, refused.json()["error"]) == (409, "cost_limit_not_raisable")
    assert says in refused.json()["message"]
    assert env.team.get_run(run_id) == before
    resumed = resume(env, run_id)
    assert resumed.status_code == 202 and resumed.json()["budget_raises"] == []


def test_a_paused_run_resumes_as_before(env: Env) -> None:
    run_id = env.start()["id"]
    env.call("POST", f"/api/runs/{run_id}/pause")
    resumes_only_without_a_limit(env, run_id, "did not stop on its own cost limit")


async def test_a_run_paused_right_after_a_raise_resumes_as_before(env: Env) -> None:
    run_id = await stopped(env)
    assert resume(env, run_id, json={"max_cost_usd": 5}).status_code == 202
    assert env.call("POST", f"/api/runs/{run_id}/pause").json()["state"] == "paused"
    assert env.call("GET", f"/api/runs/{run_id}").json()["cost_raise"] is None
    assert resume(env, run_id).status_code == 202


async def test_a_run_stopped_at_the_team_cap_resumes_as_before(env: Env) -> None:
    settings = env.team.settings()
    settings.monthly_cap_usd = LIMIT
    env.team.save_settings(settings, ADMIN)
    run_id = await stopped(env, max_cost_usd=5.0)
    settings.monthly_cap_usd = 50.0
    env.team.save_settings(settings, ADMIN)
    resumes_only_without_a_limit(env, run_id, "team's monthly cap")


async def test_a_run_stopped_on_time_resumes_as_before(env: Env) -> None:
    run_id = await stopped(env, max_cost_usd=5.0, max_wall_clock_s=0.05)
    memory = env.cache.memory(run_id)
    meta = env.team.get_run(run_id)
    assert memory is not None and meta.run_id is not None
    assert memory.get(Run, meta.run_id).usage.cost_usd < 5.0
    resumes_only_without_a_limit(env, run_id, "time limit")
