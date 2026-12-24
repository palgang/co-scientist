"""A run keeps the models it was submitted with (specs/009 US3, US5; FR-006, FR-008, FR-016)."""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

import pytest

from co_scientist.config import AppConfig, parse_config
from co_scientist.hosted.launcher import RecordingLauncher
from co_scientist.hosted.records import HostedState, RunMeta, RunModels
from co_scientist.hosted.snapshot import SnapshotCache
from co_scientist.hosted.store import LocalBlobStore
from co_scientist.hosted.team import Team, meta_key
from co_scientist.hosted.worker import Worker, WorkerOptions
from co_scientist.models.base import AgentName
from co_scientist.models.run import Budget, Run
from co_scientist.models.telemetry import ModelCallRecord
from tests.contract.test_hosted_api import ADMIN
from tests.contract.test_hosted_models_api import SECRETS, ModelsEnv
from tests.integration.test_hosted_runs import GOAL, fake_registry
from tests.unit.test_model_choice import MODELS, config

CHOICE = RunModels(
    chosen={"generation": "flash", "ranking": "pro"},
    default_model="opus",
    defaults={a.value: "opus" for a in AgentName if a != AgentName.SAFETY},
)


@pytest.fixture
def team(tmp_path: Path) -> Team:
    return Team(LocalBlobStore(tmp_path / "bucket"), seed_admins=[ADMIN])


def worker(team: Team, workdir: Path, cfg: AppConfig, **options: Any) -> Worker:
    opts = WorkerOptions(execution="exec-1", tick_s=0.001, snapshot_every_s=0.0, **options)
    return Worker(team, cfg, RecordingLauncher(), workdir, fake_registry, opts)


def new_run(team: Team, models: RunModels | None = CHOICE, iterations: int = 1) -> RunMeta:
    budget = Budget(max_iterations=iterations)
    return team.create_run(
        RunMeta(owner="ann@lab.eu", goal_text=GOAL, budget=budget, models=models)
    )


def calls(team: Team, meta: RunMeta, where: Path) -> list[ModelCallRecord]:
    memory = SnapshotCache(team.store, where).memory(meta.id)
    assert memory is not None
    return memory.list(ModelCallRecord)


def profiles_used(records: list[ModelCallRecord]) -> dict[str, set[str]]:
    used: dict[str, set[str]] = {}
    for call in records:
        used.setdefault(call.agent.value, set()).add(call.model_profile)
    return used


def changed_config() -> AppConfig:
    """The deployment after an administrator moved every default and redefined a profile."""
    models = {**MODELS, "flash": {**MODELS["flash"], "model": "google/gemini-9-other"}}
    return parse_config({"models": models, "agents": {"default": "tiny", "safety": "opus"}}, "t2")


async def test_each_agent_uses_its_model_and_safety_the_deployments(
    team: Team, tmp_path: Path
) -> None:
    meta = await worker(team, tmp_path / "w", config()).run_segment(new_run(team).id)
    assert meta.state == HostedState.COMPLETED, meta.status_message
    used = profiles_used(calls(team, meta, tmp_path / "r"))
    assert used.pop("generation") == {"flash"}
    assert used.pop("ranking") == {"pro"}
    assert used.pop("safety") == {"opus"}
    assert used and all(names == {"opus"} for names in used.values()), used
    assert meta.unpriced_calls > 0, "flash has no price, so its calls count as unknown price"
    assert meta.models == CHOICE


async def test_the_models_survive_a_new_worker_and_a_changed_deployment(
    team: Team, tmp_path: Path
) -> None:
    meta = new_run(team, iterations=2)
    ticks = itertools.count(step=1000.0)
    first = await worker(
        team, tmp_path / "w1", config(), clock=lambda: next(ticks), segment_seconds=60
    ).run_segment(meta.id)
    assert first.state == HostedState.BETWEEN_SEGMENTS, first.status_message
    before = len(calls(team, first, tmp_path / "r1"))
    team.set_allowed_models([], ADMIN)

    second = await worker(team, tmp_path / "w2", changed_config()).run_segment(meta.id)
    assert second.state == HostedState.COMPLETED, second.status_message
    after = calls(team, second, tmp_path / "r2")
    assert len(after) > before
    used = profiles_used(after)
    assert used["generation"] == {"flash"} and used["ranking"] == {"pro"}
    assert used["reflection"] == {"opus"}
    flash = {c.requested_model for c in after if c.model_profile == "flash"}
    assert flash == {"google/gemini-2.5-flash"}, "the redefined profile must not take over"


async def test_a_catalogue_model_runs_like_a_configured_one(team: Team, tmp_path: Path) -> None:
    """US6: chosen by ID, kept with the run, and no unused catalogue model in its record."""
    choice = CHOICE.model_copy(update={"chosen": {"generation": "gemini-4-neon"}})
    meta = new_run(team, choice, iterations=2)
    ticks = itertools.count(step=1000.0)
    first = await worker(
        team, tmp_path / "w1", config(), clock=lambda: next(ticks), segment_seconds=60
    ).run_segment(meta.id)
    assert first.state == HostedState.BETWEEN_SEGMENTS, first.status_message
    second = await worker(team, tmp_path / "w2", config()).run_segment(meta.id)
    assert second.state == HostedState.COMPLETED, second.status_message
    made = [c for c in calls(team, second, tmp_path / "r") if c.agent == AgentName.GENERATION]
    assert {c.requested_model for c in made} == {"google/gemini-4-neon"}
    memory = SnapshotCache(team.store, tmp_path / "r").memory(meta.id)
    assert memory is not None and second.run_id is not None
    assert set(memory.get(Run, second.run_id).config.profiles) == {*MODELS, "gemini-4-neon"}


async def test_defaults_are_those_recorded_when_the_run_was_submitted(
    team: Team, tmp_path: Path
) -> None:
    """The deployment changed while the run was still queued."""
    meta = await worker(team, tmp_path / "w", changed_config()).run_segment(new_run(team).id)
    assert meta.state == HostedState.COMPLETED, meta.status_message
    used = profiles_used(calls(team, meta, tmp_path / "r"))
    assert used["supervisor"] == used["reflection"] == {"opus"}


async def test_a_recorded_model_that_is_gone_fails_and_is_named(team: Team, tmp_path: Path) -> None:
    gone = CHOICE.model_copy(update={"chosen": {"generation": "retired"}})
    meta = new_run(team, gone)
    with pytest.raises(ValueError, match="retired"):
        await worker(team, tmp_path / "w", config()).run_segment(meta.id)
    assert team.get_run(meta.id).run_id is None


async def test_a_stored_safety_choice_is_ignored(team: Team, tmp_path: Path) -> None:
    """The API refuses it; an edited record cannot weaken the screen either."""
    edited = CHOICE.model_copy(update={"chosen": {"safety": "flash"}})
    meta = await worker(team, tmp_path / "w", config()).run_segment(new_run(team, edited).id)
    assert profiles_used(calls(team, meta, tmp_path / "r"))["safety"] == {"opus"}


async def test_a_run_stored_before_the_feature_still_runs(team: Team, tmp_path: Path) -> None:
    meta = new_run(team, None)
    raw = json.loads(meta.model_dump_json())
    del raw["models"]
    team.store.put(meta_key(meta.id), json.dumps(raw).encode())
    done = await worker(team, tmp_path / "w", config()).run_segment(meta.id)
    assert done.state == HostedState.COMPLETED, done.status_message
    used = profiles_used(calls(team, done, tmp_path / "r"))
    assert set().union(*used.values()) == {"opus"}


async def test_no_response_of_a_finished_run_names_a_project_or_endpoint(tmp_path: Path) -> None:
    env = ModelsEnv(tmp_path)
    env.allow("flash", "pro")
    meta = env.start(models=CHOICE.chosen, budget={"max_iterations": 1})
    done = await worker(env.team, tmp_path / "w", env.config).run_segment(meta["id"])
    assert done.state == HostedState.COMPLETED, done.status_message
    base = f"/api/runs/{done.id}"
    exported = env.call("GET", f"{base}/export?format=json")
    assert exported.json()["run"]["config"]["profiles"]["flash"]["model"]
    hyps = env.call("GET", f"{base}/hypotheses").json()
    paths = ["", "/hypotheses", f"/hypotheses/{hyps[0]['id']}", "/tournament", "/sources"]
    texts = [exported.text, env.call("GET", f"{base}/export?format=md").text]
    texts += [env.call("GET", base + path).text for path in [*paths, "/overview"]]
    for text in texts:
        # The location is shown on purpose: provenance names where each call was processed.
        assert not [s for s in SECRETS if s != "europe-west4" and s in text]
        assert not [k for k in ("project_id", "base_url", "api_key_env") if f'"{k}"' in text]
    memory = SnapshotCache(env.team.store, tmp_path / "r").memory(done.id)
    assert memory is not None and done.run_id is not None
    stored = memory.get(Run, done.run_id).config.profiles["flash"]
    assert stored.project_id == "secret-proj", "the workspace keeps what a resume needs"


async def test_a_tuned_models_full_id_does_not_show_its_project(tmp_path: Path) -> None:
    """A tuned model's ID can be a resource path that starts with the project."""
    tuned = {"provider": "gemini", "model": "projects/secret-proj/locations/eu/models/gemini-mine"}
    cfg = parse_config(
        {"models": {**MODELS, "tuned": tuned}, "agents": {"default": "opus"}}, "tuned.toml"
    )
    env = ModelsEnv(tmp_path, cfg)
    env.allow("tuned")
    meta = env.start(models={"generation": "tuned"}, budget={"max_iterations": 1})
    done = await worker(env.team, tmp_path / "w", cfg).run_segment(meta["id"])
    assert done.state == HostedState.COMPLETED, done.status_message
    base = f"/api/runs/{done.id}"
    hyps = env.call("GET", f"{base}/hypotheses").json()
    paths = ["", "/export?format=json", "/export?format=md"]
    paths += [f"/hypotheses/{h['id']}" for h in hyps]
    texts = [env.call("GET", base + path).text for path in paths]
    assert not [t for t in texts if "secret-proj" in t]
    assert any("gemini-mine" in t for t in texts), "the model itself is still named"
