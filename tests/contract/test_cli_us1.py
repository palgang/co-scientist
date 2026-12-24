"""CLI output shapes and exit codes (contracts/cli.md)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from co_scientist import cli
from co_scientist.models.model_config import ModelProfile
from co_scientist.providers.fake import FakeModelProvider, RecordedResponse, Recording
from co_scientist.providers.registry import ProviderRegistry
from tests.conftest import FIXTURES

RECORDINGS = FIXTURES / "recordings" / "us1" / "recordings.json"
runner = CliRunner()


@pytest.fixture
def fake_providers(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Every provider the CLI builds replays the US1 recordings."""
    original = ProviderRegistry.__init__

    def patched(
        self: ProviderRegistry,
        profiles: dict[str, ModelProfile],
        factory: Any = None,
        region_policy: Any = None,
    ) -> None:
        original(
            self,
            profiles,
            factory=lambda profile: FakeModelProvider.from_file(profile, RECORDINGS),
            region_policy=region_policy,
        )

    monkeypatch.setattr(ProviderRegistry, "__init__", patched)
    yield


def invoke(tmp_path: Path, *args: str, config: Path | None = None, json_output: bool = True) -> Any:
    base = ["--workspace", str(tmp_path / "ws")]
    if json_output:
        base.append("--json")
    if config is not None:
        base += ["--config", str(config)]
    return runner.invoke(cli.app, [*base, *args])


def parse(result: Any) -> Any:
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


MIXED_CONFIG = """
[models.opus]
provider = "anthropic"
model = "claude-opus-5-5"

[models.local]
provider = "openai_compatible"
model = "llama"
base_url = "http://gpu.internal:8000/v1"

[agents]
default = "opus"

[agents.ranking]
model = "local"
"""


def test_models_list(tmp_path: Path) -> None:
    config = tmp_path / "co-scientist.toml"
    config.write_text(MIXED_CONFIG)
    data = parse(invoke(tmp_path, "models", "list", config=config))
    assert set(data) == {
        "source",
        "profiles",
        "agents",
        "embedding_model",
        "similarity",
        "literature",
    }
    agents = {row["agent"]: row for row in data["agents"]}
    assert agents["generation"]["profile"] == "opus"
    assert agents["ranking"]["profile"] == "local"
    assert agents["ranking"]["structured_output"] == "json_mode"
    # specs/007: scholarly APIs by default, with web search as the run-time fallback.
    assert agents["generation"]["literature"] == "client_tools"
    assert agents["generation"]["literature_source"] == "scholarly_api"
    assert agents["generation"]["web_fallback"] == "available"
    assert agents["ranking"]["literature_source"] == "none"
    assert agents["ranking"]["web_fallback"] is None
    # With no embedding profile, `auto` resolves to TF-IDF and costs no model calls.
    assert data["similarity"] == "auto"
    assert agents["proximity"]["similarity"] == "tf_idf"
    assert agents["generation"]["similarity"] is None
    assert data["profiles"]["local"]["base_url"] == "http://gpu.internal:8000/v1"
    # Only the name of the environment variable is shown, never a credential value.
    assert '"api_key"' not in json.dumps(data)


def test_invalid_config_is_a_user_error(tmp_path: Path) -> None:
    config = tmp_path / "bad.toml"
    config.write_text('[models.m]\nprovider = "nope"\nmodel = "x"\n')
    result = invoke(tmp_path, "models", "list", config=config)
    assert result.exit_code == cli.EXIT_USER
    assert "provider must be one of" in json.loads(result.output)["error"]


def test_models_check_reports_unreachable_endpoints(tmp_path: Path) -> None:
    config = tmp_path / "co-scientist.toml"
    config.write_text(
        '[models.local]\nprovider = "openai_compatible"\nmodel = "x"\n'
        'base_url = "http://127.0.0.1:9/v1"\n\n[agents]\ndefault = "local"\n'
    )
    result = invoke(tmp_path, "models", "check", config=config)
    assert result.exit_code == cli.EXIT_USER
    data = json.loads(result.output)
    assert data["ok"] is False
    assert "unreachable" in data["endpoints"]["local"]


def test_goal_run_and_hypotheses_flow(tmp_path: Path, fake_providers: None) -> None:
    goal = parse(
        invoke(
            tmp_path,
            "goal",
            "new",
            "Explain stress-induced nutrient uptake",
            "--constraint",
            "cheap",
        )
    )
    assert goal["safety_verdict"] == "allowed" and goal["goal_id"].startswith("goal_")

    run = parse(
        invoke(
            tmp_path,
            "run",
            "plan",
            goal["goal_id"],
            "--max-iterations",
            "1",
            "--concurrency",
            "4",
            "--hypotheses",
            "12",
        )
    )
    assert run["status"] == "draft"
    assert len(run["config"]["evaluation_criteria"]) == 3
    assert run["config"]["agent_models"]["generation"]["settings"]["effort"] == "high"

    edited = parse(invoke(tmp_path, "run", "edit", run["id"], "--criterion", "Only this one"))
    assert edited["config"]["evaluation_criteria"] == ["Only this one"]

    # Seeded, so match pairing is reproducible and these assertions are deterministic.
    finished = parse(invoke(tmp_path, "run", "start", run["id"], "--seed", "7"))
    assert finished["status"] == "completed"
    assert finished["stop_reason"] == "max_iterations"
    assert finished["usage"]["tokens"] > 0

    listed = parse(invoke(tmp_path, "hypotheses", "list", run["id"]))
    assert len(listed) >= 10
    assert [row["rank"] for row in listed] == list(range(1, len(listed) + 1))
    assert all(row["status"] == "ranked" and row["matches"] >= 1 for row in listed)
    # Every hypothesis meets the match quota unless it is a flagged near-duplicate, which has no
    # eligible opponent to play (an evolved hypothesis often closely resembles its parent).
    assert sum(1 for row in listed if row["matches"] >= 3) >= 10
    assert listed[0]["elo"] >= listed[-1]["elo"]

    shown = parse(invoke(tmp_path, "hypotheses", "show", listed[0]["id"]))
    assert set(shown) == {"hypothesis", "reviews", "matches", "elo_history", "sources"}
    assert shown["hypothesis"]["provenance"]["agent"] == "generation"
    assert shown["hypothesis"]["provenance"]["model_profile"] == "opus"
    assert shown["reviews"] and shown["matches"]
    assert len(shown["elo_history"]) == len(shown["matches"])

    text = invoke(tmp_path, "hypotheses", "show", listed[0]["id"], json_output=False)
    assert text.exit_code == 0
    assert "Unverified hypothesis" in text.output


def test_refused_goal_exits_with_code_2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refusing(
        self: ProviderRegistry,
        profiles: dict[str, ModelProfile],
        factory: Any = None,
        region_policy: Any = None,
    ) -> None:
        self.profiles = profiles
        self.region_policy = region_policy
        self._factory = lambda profile: FakeModelProvider(
            profile,
            [
                Recording(
                    match="safety screening agent",
                    responses=[
                        RecordedResponse(
                            json={"allowed": False, "reason": "Potential for serious harm."}
                        )
                    ],
                )
            ],
        )
        self._providers = {}

    monkeypatch.setattr(ProviderRegistry, "__init__", refusing)
    result = invoke(tmp_path, "goal", "new", "A disallowed goal")
    assert result.exit_code == cli.EXIT_REFUSED
    assert json.loads(result.output)["safety_verdict"] == "refused"


def test_tiny_token_budget_exits_with_code_3(tmp_path: Path, fake_providers: None) -> None:
    goal = parse(invoke(tmp_path, "goal", "new", "Explain stress-induced nutrient uptake"))
    result = invoke(tmp_path, "run", "plan", goal["goal_id"], "--budget-tokens", "100")
    assert result.exit_code == cli.EXIT_BUDGET
    assert "too small" in json.loads(result.output)["error"]


def test_capability_gap_exits_with_code_5(tmp_path: Path, fake_providers: None) -> None:
    config = tmp_path / "co-scientist.toml"
    config.write_text(
        '[models.local]\nprovider = "openai_compatible"\nmodel = "x"\nbase_url = "http://h/v1"\n\n'
        '[agents]\ndefault = "local"\n\n[literature]\nsource = "builtin"\nfallback = "none"\n'
    )
    goal = parse(invoke(tmp_path, "goal", "new", "Explain X", config=config))
    result = invoke(tmp_path, "run", "plan", goal["goal_id"], config=config)
    assert result.exit_code == cli.EXIT_CAPABILITY
    assert "built-in web search" in json.loads(result.output)["error"]


def test_unknown_ids_are_user_errors(tmp_path: Path, fake_providers: None) -> None:
    for args in (("run", "start", "run_missing"), ("hypotheses", "show", "hyp_missing")):
        result = invoke(tmp_path, *args)
        assert result.exit_code == cli.EXIT_USER
        assert "not found" in json.loads(result.output)["error"]
