"""Hosted wiring from the environment and the `hosted` CLI (specs/003 T013, T017)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from co_scientist import cli
from co_scientist.config import ConfigError
from co_scientist.hosted import runtime
from co_scientist.hosted.identity import DevIdentity, IapIdentity
from co_scientist.hosted.launcher import CloudRunJobLauncher, SubprocessLauncher
from co_scientist.hosted.records import HostedState, RunMeta
from co_scientist.hosted.store import LocalBlobStore
from co_scientist.hosted.team import CONFIG_KEY, Team
from co_scientist.models.run import Budget

runner = CliRunner()
EXAMPLE = Path(__file__).parents[2] / "examples" / "config" / "vertex-eu.toml"


def local_env(tmp_path: Path, **extra: str) -> dict[str, str]:
    return {runtime.STORE_ENV: f"file://{tmp_path / 'bucket'}", **extra}


def test_the_store_is_required() -> None:
    with pytest.raises(ConfigError):
        runtime.team_from_env({})


def test_admins_are_seeded_from_the_environment(tmp_path: Path) -> None:
    team = runtime.team_from_env(local_env(tmp_path, CO_SCIENTIST_ADMINS="Boss@lab.eu, ann@lab.eu"))
    assert team.settings().admins == ["boss@lab.eu", "ann@lab.eu"]


def test_identity_is_iap_unless_a_development_user_is_set_on_a_local_store(tmp_path: Path) -> None:
    team = runtime.team_from_env(local_env(tmp_path))
    assert isinstance(
        runtime.identity_from_env(team, {runtime.AUDIENCE_ENV: "/projects/1/x"}), IapIdentity
    )
    assert isinstance(
        runtime.identity_from_env(team, {runtime.DEV_USER_ENV: "me@lab.eu"}), DevIdentity
    )
    with pytest.raises(ValueError, match="IAP audience"):
        runtime.identity_from_env(team, {})


def test_a_development_user_is_refused_with_cloud_storage(tmp_path: Path) -> None:
    team = runtime.team_from_env({runtime.STORE_ENV: "gs://bucket"})
    with pytest.raises(ValueError, match="file://"):
        runtime.identity_from_env(team, {runtime.DEV_USER_ENV: "me@lab.eu"})


def test_workers_launch_as_cloud_run_jobs_when_a_job_is_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert isinstance(runtime.launcher_from_env({}), SubprocessLauncher)
    launcher = runtime.launcher_from_env(
        {runtime.JOB_ENV: "projects/p/locations/europe-west4/jobs/w"}
    )
    assert isinstance(launcher, CloudRunJobLauncher)
    assert launcher.url.endswith("/v2/projects/p/locations/europe-west4/jobs/w:run")
    with pytest.raises(ConfigError):
        runtime.launcher_from_env({runtime.JOB_ENV: "w"})


def test_the_deployment_config_comes_from_the_team_store(tmp_path: Path) -> None:
    team = Team(LocalBlobStore(tmp_path / "bucket"))
    assert "opus" in runtime.deployment_config(team, None).profiles  # built-in defaults
    team.store.put(CONFIG_KEY, EXAMPLE.read_bytes())
    config = runtime.deployment_config(team, None)
    assert config.profiles["opus"].platform == "vertex"
    team.store.put(CONFIG_KEY, b"[models")
    with pytest.raises(ConfigError, match=CONFIG_KEY):
        runtime.deployment_config(team, None)


def test_the_app_is_built_from_the_environment(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    app = runtime.app_from_env(
        local_env(tmp_path, CO_SCIENTIST_DEV_USER="me@lab.eu", CO_SCIENTIST_WORKDIR=str(tmp_path))
    )
    client = TestClient(app)
    assert client.get("/api/me").json() == {"email": "me@lab.eu", "role": "member"}


def test_the_api_reads_the_deployments_models(tmp_path: Path) -> None:
    """specs/009 T005: from the team's stored file on each request, or an explicit file."""
    from fastapi.testclient import TestClient

    env = local_env(tmp_path, CO_SCIENTIST_DEV_USER="me@lab.eu", CO_SCIENTIST_WORKDIR=str(tmp_path))
    client = TestClient(runtime.app_from_env(env))
    assert client.get("/api/models").json()["agents"][3]["default"] == "opus"
    Team(LocalBlobStore(tmp_path / "bucket")).store.put(CONFIG_KEY, EXAMPLE.read_bytes())
    assert client.get("/api/models").json()["agents"][3]["default"] == "sonnet"
    other = tmp_path / "other.toml"
    other.write_text('[models.m]\nprovider = "gemini"\nmodel = "g"\n[agents]\ndefault = "m"\n')
    client = TestClient(runtime.app_from_env(env, config_path=other))
    assert client.get("/api/models").json()["agents"][3]["default"] == "m"


def test_hosted_worker_needs_a_run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("CO_SCIENTIST_RUN_ID", raising=False)
    result = runner.invoke(cli.app, ["hosted", "worker"])
    assert result.exit_code == 1
    assert "no run given" in result.output


def test_hosted_worker_exits_on_an_unknown_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(runtime.STORE_ENV, f"file://{tmp_path / 'bucket'}")
    monkeypatch.setenv(runtime.WORKDIR_ENV, str(tmp_path / "work"))
    result = runner.invoke(cli.app, ["hosted", "worker", "hr_missing"])
    assert result.exit_code == 1
    assert "no hosted run" in result.output


def test_hosted_worker_reads_the_run_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    team = Team(LocalBlobStore(tmp_path / "bucket"))
    meta = team.create_run(
        RunMeta(
            owner="a@lab.eu",
            goal_text="g",
            budget=Budget(max_iterations=1),
            state=HostedState.REFUSED,
        )
    )
    monkeypatch.setenv(runtime.STORE_ENV, f"file://{tmp_path / 'bucket'}")
    monkeypatch.setenv(runtime.WORKDIR_ENV, str(tmp_path / "work"))
    monkeypatch.setenv("CO_SCIENTIST_RUN_ID", meta.id)
    result = runner.invoke(cli.app, ["--json", "hosted", "worker"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["state"] == "refused"


def test_hosted_serve_reports_missing_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(runtime.STORE_ENV, raising=False)
    result = runner.invoke(cli.app, ["hosted", "serve"])
    assert result.exit_code == 1
    assert runtime.STORE_ENV in result.output
