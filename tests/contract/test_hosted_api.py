"""The team API against contracts/api.md (specs/003 T016)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from co_scientist import views
from co_scientist.config import builtin_config
from co_scientist.hosted.access import Identity
from co_scientist.hosted.api import create_app
from co_scientist.hosted.identity import Unauthenticated
from co_scientist.hosted.launcher import RecordingLauncher
from co_scientist.hosted.records import HostedState, MonthSpend, RunMeta
from co_scientist.hosted.snapshot import SnapshotCache
from co_scientist.hosted.store import LocalBlobStore
from co_scientist.hosted.team import Team
from co_scientist.hosted.worker import Worker, WorkerOptions
from co_scientist.models.hypothesis import Hypothesis, HypothesisAuthor, HypothesisStatus
from co_scientist.models.run import Budget, Run
from co_scientist.models.telemetry import SourceRecord
from tests.integration.test_hosted_runs import fake_registry

ADMIN, ANN, BOB = "boss@lab.eu", "ann@lab.eu", "bob@lab.eu"
GOAL = "Explain stress-induced nutrient uptake"


def header_identity(headers: Mapping[str, str]) -> Identity:
    email = headers.get("x-test-user")
    if not email:
        raise Unauthenticated("missing IAP identity")
    return Identity(email=email)


class Env:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp_path = tmp_path
        self.team = Team(LocalBlobStore(tmp_path / "bucket"), seed_admins=[ADMIN])
        self.launcher = RecordingLauncher()
        self.cache = SnapshotCache(self.team.store, tmp_path / "cache")
        self.client = TestClient(create_app(self.team, self.launcher, header_identity, self.cache))

    def call(self, method: str, path: str, user: str | None = ANN, **kwargs: Any) -> Any:
        headers = {"x-test-user": user} if user else {}
        return self.client.request(method, path, headers=headers, **kwargs)

    def start(self, user: str = ANN, **body: Any) -> dict[str, Any]:
        response = self.call("POST", "/api/runs", user, json={"goal": GOAL, **body})
        assert response.status_code == 201, response.text
        return dict(response.json())

    async def work(self, run_id: str) -> RunMeta:
        opts = WorkerOptions(execution="exec-test", tick_s=0.001, snapshot_every_s=0.0)
        worker = Worker(
            self.team, builtin_config(), self.launcher, self.tmp_path / "work", fake_registry, opts
        )
        return await worker.run_segment(run_id)


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


ROUTES = [
    ("GET", "/api/me"),
    ("GET", "/api/settings"),
    ("PUT", "/api/settings"),
    ("GET", "/api/runs"),
    ("POST", "/api/runs"),
    ("GET", "/api/runs/hr_x"),
    ("GET", "/api/runs/hr_x/hypotheses"),
    ("GET", "/api/runs/hr_x/hypotheses/hyp_x"),
    ("GET", "/api/runs/hr_x/tournament"),
    ("GET", "/api/runs/hr_x/sources"),
    ("GET", "/api/runs/hr_x/overview"),
    ("GET", "/api/runs/hr_x/export"),
    ("POST", "/api/runs/hr_x/steer"),
    ("POST", "/api/runs/hr_x/pause"),
    ("POST", "/api/runs/hr_x/resume"),
    ("DELETE", "/api/runs/hr_x"),
]


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_every_route_refuses_a_caller_without_identity(env: Env, method: str, path: str) -> None:
    response = env.call(method, path, user=None, json={})
    assert response.status_code == 401
    assert response.json()["error"] == "unauthenticated"


def test_me_reports_the_role(env: Env) -> None:
    assert env.call("GET", "/api/me", ADMIN).json() == {"email": ADMIN, "role": "admin"}
    assert env.call("GET", "/api/me", ANN).json() == {"email": ANN, "role": "member"}


def test_settings_are_read_by_members_and_changed_only_by_admins(env: Env) -> None:
    current = env.call("GET", "/api/settings").json()
    assert current["monthly_cap_usd"] == 20.0
    assert current["month_spend"]["cost_usd"] == 0
    body = {k: v for k, v in current.items() if k != "month_spend"}
    body["monthly_cap_usd"] = 30.0
    assert env.call("PUT", "/api/settings", ANN, json=body).status_code == 403
    changed = env.call("PUT", "/api/settings", ADMIN, json=body)
    assert changed.status_code == 200
    assert changed.json()["monthly_cap_usd"] == 30.0
    audit = env.team.store.list("team/audit/")
    assert audit, "settings changes are audited"
    assert env.call("PUT", "/api/settings", ADMIN, json={**body, "admins": []}).status_code == 422
    assert (
        env.call("PUT", "/api/settings", ADMIN, json={**body, "monthly_cap_usd": -1}).status_code
        == 422
    )


def test_creating_a_run_queues_it_with_the_default_budget_and_starts_a_worker(env: Env) -> None:
    meta = env.start()
    assert meta["state"] == "queued"
    assert meta["owner"] == ANN
    assert meta["budget_source"] == "default"
    assert env.launcher.launched == [meta["id"]]
    mine = env.start(budget={"max_iterations": 1})
    assert mine["budget_source"] == "member"
    listed = env.call("GET", "/api/runs").json()
    assert [m["id"] for m in listed] == [mine["id"], meta["id"]]
    detail = env.call("GET", f"/api/runs/{meta['id']}").json()
    assert detail == {"meta": meta, "status": None, "cost_raise": None}
    overview = env.call("GET", f"/api/runs/{meta['id']}/overview").json()
    assert overview == {"overview": None, "feedback": None}


def test_invalid_bodies_and_unknown_runs(env: Env) -> None:
    response = env.call("POST", "/api/runs", json={"goal": ""})
    assert response.status_code == 422
    assert response.json()["error"] == "invalid_body"
    assert env.call("POST", "/api/runs", json={"goal": GOAL, "extra": 1}).status_code == 422
    assert env.call("GET", "/api/runs/hr_missing").status_code == 404
    assert env.call("GET", "/api/runs/..%2Fteam").status_code == 404


def test_creating_a_run_at_the_team_cap_is_refused_with_the_spend(env: Env) -> None:
    month = env.team.month_spend().month
    env.team.write_spend("hr_other", MonthSpend(month=month, cost_usd=20.0, unpriced_calls=2))
    response = env.call("POST", "/api/runs", json={"goal": GOAL})
    assert response.status_code == 409
    body = response.json()
    assert body["error"] == "team_cap_reached"
    assert (body["cap_usd"], body["month_spend_usd"], body["unpriced_calls"]) == (20.0, 20.0, 2)
    assert env.launcher.launched == []


def test_concurrent_runs_are_limited(env: Env) -> None:
    for _ in range(3):
        env.start()
    response = env.call("POST", "/api/runs", json={"goal": GOAL})
    assert response.status_code == 409
    assert response.json()["error"] == "too_many_runs"


def test_only_the_owner_or_an_admin_may_change_a_run(env: Env) -> None:
    run_id = env.start(ANN)["id"]
    steer = {"action": "add_hypothesis", "payload": {"summary": "x"}}
    assert env.call("POST", f"/api/runs/{run_id}/steer", BOB, json=steer).status_code == 403
    assert env.call("POST", f"/api/runs/{run_id}/pause", BOB).status_code == 403
    assert env.call("DELETE", f"/api/runs/{run_id}", BOB).status_code == 403
    assert env.call("GET", f"/api/runs/{run_id}", BOB).status_code == 200
    assert env.call("POST", f"/api/runs/{run_id}/steer", ADMIN, json=steer).status_code == 202
    assert (
        env.call("POST", f"/api/runs/{run_id}/steer", ANN, json={"action": "explode"}).status_code
        == 422
    )


def test_pause_resume_and_delete_a_queued_run(env: Env) -> None:
    run_id = env.start()["id"]
    paused = env.call("POST", f"/api/runs/{run_id}/pause")
    assert paused.status_code == 202
    assert paused.json()["state"] == "paused"
    assert env.call("POST", f"/api/runs/{run_id}/pause").status_code == 409
    resumed = env.call("POST", f"/api/runs/{run_id}/resume")
    assert resumed.status_code == 202
    assert resumed.json()["state"] == "queued"
    assert env.launcher.launched == [run_id, run_id]
    assert env.call("DELETE", f"/api/runs/{run_id}").status_code == 204
    assert env.call("GET", f"/api/runs/{run_id}").status_code == 404
    assert env.call("GET", "/api/runs").json() == []
    assert env.team.store.list(f"runs/{run_id}/") == [f"runs/{run_id}/meta.json"]


def test_pausing_a_running_run_asks_its_worker(env: Env) -> None:
    run_id = env.start()["id"]
    env.team.update_run(run_id, lambda m: setattr(m, "state", HostedState.RUNNING))
    assert env.call("POST", f"/api/runs/{run_id}/pause").json()["state"] == "running"
    assert [r.action for _, r in env.team.inbox(run_id)] == ["pause"]


async def test_results_match_the_cli_json_and_steering_reaches_the_worker(env: Env) -> None:
    run_id = env.start(budget={"max_iterations": 1})["id"]
    env.call(
        "POST",
        f"/api/runs/{run_id}/steer",
        json={
            "action": "add_hypothesis",
            "payload": {"summary": "Transporter phosphorylation gates uptake."},
        },
    )
    meta = await env.work(run_id)
    assert meta.state == HostedState.COMPLETED
    memory = SnapshotCache(env.team.store, env.tmp_path / "check").memory(run_id)
    assert memory is not None
    run = memory.get(Run, meta.run_id)  # type: ignore[arg-type]

    detail = env.call("GET", f"/api/runs/{run_id}").json()
    assert detail["meta"]["state"] == "completed"
    assert detail["status"] == json.loads(json.dumps(views.status_payload(memory, run)))

    rows = env.call("GET", f"/api/runs/{run_id}/hypotheses").json()
    assert rows == json.loads(
        json.dumps(views.hypothesis_rows(views.ranked(memory, run.id, False)))
    )
    assert rows, "a completed run has ranked hypotheses"
    everything = env.call("GET", f"/api/runs/{run_id}/hypotheses", params={"all": "true"}).json()
    assert any(r["author"] == HypothesisAuthor.SCIENTIST.value for r in everything)

    shown = env.call("GET", f"/api/runs/{run_id}/hypotheses/{rows[0]['id']}").json()
    h = memory.get(Hypothesis, rows[0]["id"])
    assert shown == json.loads(json.dumps(views.hypothesis_detail(memory, h).payload()))

    board = env.call("GET", f"/api/runs/{run_id}/tournament").json()
    assert set(board) == {"matches", "elo_history", "clusters"}
    assert board["matches"], "the tournament played matches"
    played = {m["a_id"] for m in board["matches"]} | {m["b_id"] for m in board["matches"]}
    assert set(board["elo_history"]) == played

    sources = env.call("GET", f"/api/runs/{run_id}/sources").json()
    retrieved = memory.list(SourceRecord, run_id=run.id)
    assert retrieved, "the run retrieved sources"
    assert sources == [{"id": s.id, "title": s.title, "url": s.url} for s in retrieved]

    md = env.call("GET", f"/api/runs/{run_id}/export")
    assert md.status_code == 200
    assert md.headers["content-disposition"] == f'attachment; filename="{run_id}.md"'
    assert "Unverified" in md.text or "unverified" in md.text
    js = env.call("GET", f"/api/runs/{run_id}/export", params={"format": "json"})
    assert js.json()["run"]["id"] == run.id

    # specs/006: the run page's overview is the export's, and the feedback its latest iteration.
    shown_overview = env.call("GET", f"/api/runs/{run_id}/overview").json()
    assert set(shown_overview) == {"overview", "feedback"}
    assert shown_overview["overview"] is not None, "a completed run has an overview"
    assert shown_overview["overview"] == js.json()["overview"]
    feedback = js.json()["feedback"]
    assert feedback, "the run wrote per-iteration feedback"
    latest = max(feedback, key=lambda m: (m["iteration"], m["created_at"]))
    assert shown_overview["feedback"] == latest


async def test_withheld_hypotheses_are_never_served(env: Env) -> None:
    run_id = env.start(budget={"max_iterations": 1})["id"]
    meta = await env.work(run_id)
    # Withhold one hypothesis in the stored workspace, as the safety screen would.
    work_db = env.tmp_path / "edit" / "workspace.db"
    from co_scientist.hosted.snapshot import SnapshotWriter, download
    from co_scientist.memory.sqlite_store import SQLiteMemory

    generation = download(env.team.store, run_id, work_db)
    memory = SQLiteMemory(work_db)
    target = views.ranked(memory, meta.run_id or "", False)[0]
    target.status = HypothesisStatus.WITHHELD
    memory.put(target)
    memory.close()
    SnapshotWriter(env.team.store, run_id, generation).upload(work_db)

    ids = [
        r["id"]
        for r in env.call("GET", f"/api/runs/{run_id}/hypotheses", params={"all": "true"}).json()
    ]
    assert target.id not in ids
    assert env.call("GET", f"/api/runs/{run_id}/hypotheses/{target.id}").status_code == 404
    board = env.call("GET", f"/api/runs/{run_id}/tournament").json()
    assert target.id not in board["elo_history"]
    assert all(target.id not in c["member_ids"] for c in board["clusters"])
    # The overview was written before the withholding, so it is not served (specs/006 FR-005).
    shown = env.call("GET", f"/api/runs/{run_id}/overview")
    assert shown.status_code == 200
    assert shown.json() == {"overview": None, "feedback": None}
    assert target.id not in shown.text


async def test_steering_a_stopped_run_starts_a_worker_to_apply_it(env: Env) -> None:
    run_id = env.start(budget={"max_iterations": 1})["id"]
    month = env.team.month_spend().month
    env.team.write_spend("hr_other", MonthSpend(month=month, cost_usd=20.0))
    stopped = await env.work(run_id)  # the cap was reached meanwhile: it stops at once
    assert stopped.state == HostedState.STOPPED
    env.launcher.launched.clear()
    late = {"action": "add_hypothesis", "payload": {"summary": "Late idea."}}
    assert env.call("POST", f"/api/runs/{run_id}/steer", json=late).status_code == 202
    assert env.launcher.launched == [run_id]
    await env.work(run_id)
    everything = env.call("GET", f"/api/runs/{run_id}/hypotheses", params={"all": "true"}).json()
    assert "Late idea." in [r["summary"] for r in everything]
    target = everything[0]["id"]
    review = {
        "action": "add_review",
        "payload": {"hypothesis_id": target, "critique": "Weak mechanism."},
    }
    assert env.call("POST", f"/api/runs/{run_id}/steer", json=review).status_code == 202
    await env.work(run_id)
    shown = env.call("GET", f"/api/runs/{run_id}/hypotheses/{target}").json()
    assert "Weak mechanism." in [r["critique"] for r in shown["reviews"]], (
        "a review without a verdict passes"
    )


async def test_a_completed_run_takes_no_more_steering(env: Env) -> None:
    run_id = env.start(budget={"max_iterations": 1})["id"]
    await env.work(run_id)
    late = {"action": "add_hypothesis", "payload": {"summary": "Late idea."}}
    response = env.call("POST", f"/api/runs/{run_id}/steer", json=late)
    assert response.status_code == 409
    assert response.json()["error"] == "not_steerable"


def test_a_refused_run_cannot_be_steered(env: Env) -> None:
    run_id = env.team.create_run(
        RunMeta(
            owner=ANN, goal_text=GOAL, budget=Budget(max_iterations=1), state=HostedState.REFUSED
        )
    ).id
    steer = {"action": "add_hypothesis", "payload": {"summary": "x"}}
    response = env.call("POST", f"/api/runs/{run_id}/steer", json=steer)
    assert response.status_code == 409
    assert response.json()["error"] == "not_steerable"


def test_sources_of_a_run_before_planning_and_of_an_unknown_run(env: Env) -> None:
    run_id = env.start()["id"]
    assert env.call("GET", f"/api/runs/{run_id}/sources").json() == []
    assert env.call("GET", "/api/runs/hr_unknown/sources").status_code == 404
