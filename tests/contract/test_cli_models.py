"""Choosing models with `run plan` (specs/009 contracts/cli.md)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from co_scientist import cli
from co_scientist.config import load_config
from co_scientist.hosted.runtime import STORE_ENV
from co_scientist.hosted.store import LocalBlobStore
from co_scientist.hosted.team import Team
from tests.contract.test_cli_us1 import fake_providers, invoke, parse
from tests.contract.test_hosted_models_api import ModelsEnv

__all__ = ["fake_providers"]

CONFIG = """
[models.opus]
provider = "anthropic"
model = "claude-opus-5-5"

[models.flash]
provider = "openai_compatible"
platform = "vertex"
project_id = "secret-proj"
region = "europe-west4"
model = "google/gemini-2.5-flash"

[models.pro]
provider = "gemini"
model = "gemini-3-pro"

[models.tiny]
provider = "gemini"
model = "gemini-nano"
capabilities = { context_window = 4096 }

[models.local]
provider = "openai_compatible"
model = "llama"
base_url = "http://gpu.internal:8000/v1"

[agents]
default = "opus"
"""


class Cli:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp_path = tmp_path
        self.config = tmp_path / "co-scientist.toml"
        self.config.write_text(CONFIG)
        self.goal = parse(invoke(tmp_path, "goal", "new", "Explain X", config=self.config))[
            "goal_id"
        ]

    def plan(self, *args: str) -> Any:
        return invoke(self.tmp_path, "run", "plan", self.goal, *args, config=self.config)

    def error(self, *args: str) -> tuple[int, str]:
        result = self.plan(*args)
        return result.exit_code, json.loads(result.output).get("error", "")


@pytest.fixture
def app(tmp_path: Path, fake_providers: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[Cli]:
    monkeypatch.delenv(STORE_ENV, raising=False)
    yield Cli(tmp_path)


@pytest.fixture
def team(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Team:
    monkeypatch.setenv(STORE_ENV, f"file://{tmp_path / 'bucket'}")
    return Team(LocalBlobStore(tmp_path / "bucket"), seed_admins=["boss@lab.eu"])


def test_the_safety_model_cannot_be_chosen(app: Cli) -> None:
    code, message = app.error("--model", "safety=flash")
    assert code == cli.EXIT_USER
    assert message.startswith("safety: the safety screen always uses the deployment's model")


def test_the_default_model_option_leaves_safety_alone(app: Cli) -> None:
    run = parse(app.plan("--default-model", "local"))["config"]
    assert run["default_model"] == "local"
    assert run["agent_models"]["safety"]["model"] == "opus"


def test_without_a_deployment_any_configured_model_may_be_chosen(app: Cli) -> None:
    run = parse(app.plan("--model", "ranking=local"))["config"]
    assert run["agent_models"]["ranking"]["model"] == "local"
    assert app.error("--model", "ranking=nope") == (1, "ranking: unknown model 'nope'")
    assert app.error("--model", "nonsense")[0] == cli.EXIT_USER


def test_a_missing_capability_exits_with_code_5(app: Cli) -> None:
    code, message = app.error("--model", "ranking=tiny")
    assert code == cli.EXIT_CAPABILITY
    assert message.startswith("ranking: ") and "context window" in message


def test_a_deployments_list_applies(app: Cli, team: Team) -> None:
    refused = (1, "ranking: 'flash' is not one of the allowed models")
    assert app.error("--model", "ranking=flash") == refused, "nothing is allowed yet"
    team.set_allowed_models(["flash"], "boss@lab.eu")
    run = parse(app.plan("--model", "ranking=flash"))["config"]
    assert run["agent_models"]["ranking"]["model"] == "flash"
    code, message = app.error("--default-model", "local")
    assert code == 1 and "generation: 'local' is not one of the allowed models" in message
    parse(app.plan())  # no choice, no list needed


def test_a_catalogue_model_needs_no_profile(app: Cli) -> None:
    run = parse(app.plan("--model", "ranking=gemini-4-neon"))["config"]
    assert run["profiles"]["gemini-4-neon"]["project_id"] == "secret-proj"
    assert "gemini-4-argon" not in run["profiles"]
    run = parse(app.plan("--default-model", "gemini-3.8-flash"))["config"]
    assert run["default_model"] == "gemini-3.8-flash"
    assert run["agent_models"]["safety"]["model"] == "opus"


def test_an_unreadable_deployment_refuses_the_choice(
    app: Cli, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(STORE_ENV, "nonsense://x")
    code, message = app.error("--model", "ranking=flash")
    assert code == cli.EXIT_USER and "allowed models" in message


@pytest.mark.parametrize(
    "models",
    [
        {},
        {"generation": "flash"},
        {"generation": "flash", "supervisor": "flash", "meta_review": "flash"},
        {"generation": "pro"},
        {"generation": "local"},
        {"generation": "missing"},
        {"ranking": "tiny"},
        {"ranking": "gemini-4-neon"},
        {"ranking": "gemini-4-argon"},
        {"safety": "flash"},
        {"embedding": "flash"},
        {"nobody": "flash", "ranking": "opus"},
    ],
)
def test_the_cli_and_the_api_give_the_same_answer(
    app: Cli, team: Team, models: dict[str, str]
) -> None:
    """SC-004."""
    team.set_allowed_models(["flash", "tiny", "gemini-4-neon"], "boss@lab.eu")
    api = ModelsEnv(app.tmp_path, load_config(app.config))
    response = api.call("POST", "/api/runs", json={"goal": "Explain X", "models": models})
    args = [arg for agent, name in models.items() for arg in ("--model", f"{agent}={name}")]
    result = app.plan(*args)
    assert (response.status_code == 201) == (result.exit_code == 0), result.output
    if result.exit_code:
        assert json.loads(result.output)["error"] == response.json()["message"]
