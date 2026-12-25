"""Choosing models over the team API (specs/009 contracts/api.md)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from co_scientist.config import AppConfig, ConfigError, parse_config
from co_scientist.hosted.api import create_app
from co_scientist.hosted.records import RunMeta, TeamSettings
from co_scientist.hosted.snapshot import SnapshotWriter, download
from co_scientist.hosted.team import SETTINGS_KEY
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName
from co_scientist.models.run import Budget
from co_scientist.models.telemetry import AgentTask, TaskStatus
from tests.contract.test_hosted_api import ADMIN, ANN, GOAL, Env, header_identity
from tests.unit.test_model_choice import MODELS, config

SECRETS = ["secret-proj", "secret-host", "SECRET_KEY", "europe-west4", "googleapis"]


class ModelsEnv(Env):
    """The API over a deployment whose configuration has several Gemini profiles."""

    def __init__(self, tmp_path: Path, cfg: AppConfig | None = None) -> None:
        super().__init__(tmp_path)
        self.config = cfg or config()
        self.client = TestClient(
            create_app(self.team, self.launcher, header_identity, self.cache, lambda: self.config)
        )

    def allow(self, *names: str) -> None:
        response = self.call("PUT", "/api/admin/models", ADMIN, json={"allowed": list(names)})
        assert response.status_code == 200, response.text


@pytest.fixture
def env(tmp_path: Path) -> ModelsEnv:
    return ModelsEnv(tmp_path)


def test_the_model_routes_need_an_identity(env: ModelsEnv) -> None:
    for method, path in [
        ("GET", "/api/models"),
        ("GET", "/api/admin/models"),
        ("PUT", "/api/admin/models"),
    ]:
        assert env.call(method, path, user=None, json={}).status_code == 401


# the administrator's list (US2) ------------------------------------------------------------


def test_an_admin_sees_the_gemini_profiles_and_allows_some(env: ModelsEnv) -> None:
    before = env.call("GET", "/api/admin/models", ADMIN).json()
    assert [m["name"] for m in before["models"]][:3] == ["flash", "pro", "tiny"]
    assert not any(m["allowed"] for m in before["models"])
    assert set(before["models"][0]) == {"name", "label", "capabilities", "price_known", "allowed"}
    env.allow("pro", "flash", "pro")
    after = env.call("GET", "/api/admin/models", ADMIN).json()
    assert [m["name"] for m in after["models"] if m["allowed"]] == ["flash", "pro"]
    assert env.team.settings().allowed_models == ["flash", "pro"]
    seen = env.call("GET", "/api/models").json()["models"]
    assert [m["name"] for m in seen] == ["flash", "pro"]


def test_gemini_models_missing_from_the_configuration_can_be_allowed_and_used(
    env: ModelsEnv,
) -> None:
    """US6: the catalogue's models need no profile in the configuration."""
    listed = env.call("GET", "/api/admin/models", ADMIN)
    assert "gemini-4-neon" in {m["name"] for m in listed.json()["models"]}
    assert listed.json()["outside_policy"] == []
    assert not any(secret in listed.text for secret in SECRETS)
    env.allow("gemini-4-neon")
    assert [m["name"] for m in env.call("GET", "/api/models").json()["models"]] == ["gemini-4-neon"]
    meta = env.start(models={"generation": "gemini-4-neon"})
    assert meta["models"]["chosen"] == {"generation": "gemini-4-neon"}


def test_the_admin_is_told_which_models_the_region_policy_refuses(tmp_path: Path) -> None:
    policy = {"mode": "eu", "eu_hosts": ["api.anthropic.com"]}
    env = ModelsEnv(tmp_path, config(region_policy=policy))
    data = env.call("GET", "/api/admin/models", ADMIN).json()
    assert "gemini-3.1-pro-preview" in data["outside_policy"]
    body = {"allowed": ["gemini-3.1-pro-preview"]}
    assert env.call("PUT", "/api/admin/models", ADMIN, json=body).status_code == 422


def test_a_change_to_the_list_is_audited(env: ModelsEnv) -> None:
    env.allow("flash")
    entries = [
        json.loads(blob.data)
        for key in env.team.store.list("team/audit/")
        if (blob := env.team.store.get(key))
    ]
    changes = [e for e in entries if "allowed_models" in e["changes"]]
    assert [(e["actor"], e["action"]) for e in changes] == [(ADMIN, "settings.update")]
    assert changes[0]["changes"] == {"allowed_models": [[], ["flash"]]}


def test_members_can_neither_read_nor_change_the_list(env: ModelsEnv) -> None:
    env.allow("flash")
    assert env.call("GET", "/api/admin/models", ANN).status_code == 403
    refused = env.call("PUT", "/api/admin/models", ANN, json={"allowed": []})
    assert refused.status_code == 403
    assert env.team.settings().allowed_models == ["flash"]
    assert "allowed_models" not in env.call("GET", "/api/settings", ANN).json()
    assert env.call("GET", "/api/settings", ADMIN).json()["allowed_models"] == ["flash"]


@pytest.mark.parametrize("name", ["opus", "gemma", "embed", "missing"])
def test_only_gemini_profiles_can_be_allowed(env: ModelsEnv, name: str) -> None:
    env.allow("flash")
    response = env.call("PUT", "/api/admin/models", ADMIN, json={"allowed": ["pro", name]})
    assert response.status_code == 422
    assert response.json()["error"] == "invalid_models"
    assert repr(name) in response.json()["message"]
    assert env.team.settings().allowed_models == ["flash"]


def test_the_admin_route_takes_no_profile_definitions(env: ModelsEnv) -> None:
    body = {"allowed": ["flash"], "models": {"x": {"provider": "gemini", "model": "y"}}}
    assert env.call("PUT", "/api/admin/models", ADMIN, json=body).status_code == 422


def test_a_profile_removed_from_the_deployment_is_stale_and_not_offered(env: ModelsEnv) -> None:
    env.allow("flash", "pro")
    env.config = parse_config(
        {
            "models": {k: v for k, v in MODELS.items() if k != "pro"},
            "agents": {"default": "opus"},
        },
        "t",
    )
    assert env.call("GET", "/api/admin/models", ADMIN).json()["stale"] == ["pro"]
    assert [m["name"] for m in env.call("GET", "/api/models").json()["models"]] == ["flash"]
    # A stale name does not stop an administrator from changing another setting.
    body = env.call("GET", "/api/settings", ADMIN).json()
    body.pop("month_spend")
    body["monthly_cap_usd"] = 33.0
    assert env.call("PUT", "/api/settings", ADMIN, json=body).status_code == 200


def test_the_settings_route_keeps_the_list_and_applies_the_same_rule(env: ModelsEnv) -> None:
    env.allow("flash")
    body = TeamSettings(admins=[ADMIN]).model_dump(mode="json")
    del body["allowed_models"]  # as an older client sends it
    assert env.call("PUT", "/api/settings", ADMIN, json=body).status_code == 200
    assert env.team.settings().allowed_models == ["flash"]
    body["allowed_models"] = ["opus"]
    assert env.call("PUT", "/api/settings", ADMIN, json=body).status_code == 422
    body["allowed_models"] = ["pro", "pro"]
    assert env.call("PUT", "/api/settings", ADMIN, json=body).status_code == 200
    assert env.team.settings().allowed_models == ["pro"]


# the member's choice (US1, US5) ------------------------------------------------------------


def test_the_picker_lists_the_agents_with_their_defaults(env: ModelsEnv) -> None:
    empty = env.call("GET", "/api/models").json()
    assert empty["models"] == []
    assert [a["agent"] for a in empty["agents"]] == [
        "supervisor",
        "generation",
        "reflection",
        "ranking",
        "proximity",
        "evolution",
        "meta_review",
    ]
    assert empty["agents"][0] == {
        "agent": "supervisor",
        "default": "opus",
        "default_label": "claude-opus-5-5",
    }


def test_a_run_records_the_choice_and_the_defaults(env: ModelsEnv) -> None:
    env.allow("flash", "pro")
    meta = env.start(models={"generation": "flash", "meta_review": "pro"})
    stored = env.team.get_run(meta["id"]).models
    assert stored is not None
    assert stored.chosen == {"generation": "flash", "meta_review": "pro"}
    assert stored.default_model == "opus"
    assert stored.defaults["ranking"] == "opus" and len(stored.defaults) == 7
    assert env.call("GET", f"/api/runs/{meta['id']}").json()["meta"]["models"] == meta["models"]


@pytest.mark.parametrize("body", [{}, {"models": None}, {"models": {}}])
def test_no_choice_means_all_defaults(env: ModelsEnv, body: dict[str, Any]) -> None:
    stored = env.team.get_run(env.start(**body)["id"]).models
    assert stored is not None and stored.chosen == {}


@pytest.mark.parametrize(
    ("agent", "profile", "reason"),
    [
        ("nobody", "flash", "unknown agent"),
        ("embedding", "flash", "unknown agent"),
        ("similarity", "flash", "unknown agent"),
        ("safety", "flash", "safety screen always uses the deployment's model"),
        ("generation", "opus", "not one of the allowed models"),
        ("generation", "pro", "not one of the allowed models"),
        ("generation", "missing", "not one of the allowed models"),
        ("ranking", "tiny", "context window"),
    ],
)
def test_a_refused_choice_names_the_agent_and_starts_nothing(
    env: ModelsEnv, agent: str, profile: str, reason: str
) -> None:
    env.allow("flash", "tiny")
    response = env.call("POST", "/api/runs", json={"goal": GOAL, "models": {agent: profile}})
    assert response.status_code == 422
    body = response.json()
    assert body["error"] == "invalid_models"
    assert body["message"].startswith(f"{agent}: ") and reason in body["message"]
    assert body["problems"][0]["agent"] == agent
    assert env.team.list_runs() == [] and env.launcher.launched == []


def test_every_refused_agent_is_listed(env: ModelsEnv) -> None:
    env.allow("flash")
    models = {"safety": "flash", "ranking": "nope", "generation": "flash"}
    body = env.call("POST", "/api/runs", json={"goal": GOAL, "models": models}).json()
    assert [p["agent"] for p in body["problems"]] == ["safety", "ranking"]
    assert "safety: " in body["message"] and "ranking: " in body["message"]


def test_a_model_outside_the_region_policy_is_refused(tmp_path: Path) -> None:
    policy = {"mode": "eu", "eu_hosts": ["api.anthropic.com"]}
    env = ModelsEnv(tmp_path, config(region_policy=policy))
    env.allow("pro")
    response = env.call("POST", "/api/runs", json={"goal": GOAL, "models": {"evolution": "pro"}})
    assert response.status_code == 422
    assert response.json()["message"] == (
        "evolution: model 'pro' is outside the deployment's region policy"
    )


def test_a_choice_is_not_remembered(env: ModelsEnv) -> None:
    env.allow("flash")
    before = env.call("GET", "/api/models").json()
    env.start(models={"generation": "flash"})
    assert env.call("GET", "/api/models").json() == before


def test_a_broken_configuration_is_reported_without_details(tmp_path: Path) -> None:
    env = ModelsEnv(tmp_path)

    def broken() -> AppConfig:
        raise ConfigError("team/co-scientist.toml: secret-proj is wrong")

    env.client = TestClient(create_app(env.team, env.launcher, header_identity, env.cache, broken))
    for method, path, user in [
        ("GET", "/api/models", ANN),
        ("GET", "/api/admin/models", ADMIN),
        ("POST", "/api/runs", ANN),
    ]:
        response = env.call(method, path, user, json={"goal": GOAL})
        assert response.status_code == 503, path
        assert response.json()["error"] == "config_error"
        assert "secret-proj" not in response.text


# nothing sensitive in the browser (FR-017) ---------------------------------------------------


def test_no_model_response_names_a_key_project_or_endpoint(tmp_path: Path) -> None:
    models = {
        **MODELS,
        "pro": {
            "provider": "gemini",
            "model": "gemini-3-pro",
            "base_url": "https://secret-host.example/v1",
            "api_key_env": "SECRET_KEY",
        },
        "tuned": {
            "provider": "gemini",
            "model": "projects/secret-proj/locations/eu/models/gemini-tuned",
        },
    }
    env = ModelsEnv(tmp_path, parse_config({"models": models, "agents": {"default": "opus"}}, "t"))
    env.allow("flash", "pro", "tuned")
    texts = [
        env.call("GET", "/api/models").text,
        env.call("GET", "/api/admin/models", ADMIN).text,
        env.call("GET", "/api/settings", ADMIN).text,
        json.dumps(env.start(models={"generation": "tuned", "ranking": "pro"})),
        env.call("GET", "/api/runs").text,
        env.call("POST", "/api/runs", json={"goal": GOAL, "models": {"safety": "pro"}}).text,
    ]
    for text in texts:
        assert not [s for s in SECRETS if s in text], text


def test_status_messages_do_not_quote_projects_or_urls(env: ModelsEnv) -> None:
    raw = (
        "failed 3 times in a row: ProviderError: Publisher Model `projects/secret-proj/locations/"
        "global/publishers/google/models/x` was not found, see https://secret-host/v1?project=1; "
        "API disabled in project 123456789"
    )
    meta = RunMeta(owner=ANN, goal_text="g", budget=Budget(max_iterations=1), status_message=raw)
    env.team.create_run(meta)
    for path in ["/api/runs", f"/api/runs/{meta.id}"]:
        text = env.call("GET", path).text
        assert "was not found" in text and "failed 3 times" in text
        assert not [s for s in ["secret-proj", "secret-host", "123456789"] if s in text]
    paused = env.call("POST", f"/api/runs/{meta.id}/pause").text
    assert "secret-proj" not in paused
    assert env.team.get_run(meta.id).goal_text == "g"


def test_settings_stored_before_the_feature_still_load(env: ModelsEnv) -> None:
    env.team.store.put(SETTINGS_KEY, json.dumps({"admins": [ADMIN]}).encode())
    assert env.team.settings().allowed_models == []


async def test_task_failures_do_not_quote_projects_or_urls(env: ModelsEnv) -> None:
    run_id = env.start(budget={"max_iterations": 1})["id"]
    meta = await env.work(run_id)
    db = env.tmp_path / "edit.db"
    generation = download(env.team.store, run_id, db)
    memory = SQLiteMemory(db)
    memory.put(
        AgentTask(
            run_id=str(meta.run_id),
            agent=AgentName.RANKING,
            status=TaskStatus.FAILED,
            error="ProviderError: projects/secret-proj/x not found at https://secret-host/v1",
        )
    )
    SnapshotWriter(env.team.store, run_id, generation).upload(db)
    memory.close()
    response = env.call("GET", f"/api/runs/{run_id}")
    [failure] = [f for f in response.json()["status"]["task_failures"] if f["agent"] == "ranking"]
    assert "not found" in failure["reason"]
    assert "secret-proj" not in response.text and "secret-host" not in response.text
