"""`models check` and `run start` under a region policy (specs/002 T011, contracts/config.md)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from typer.testing import CliRunner

from co_scientist import cli
from co_scientist.config import load_config
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.goal import ResearchGoal, SafetyVerdict
from co_scientist.models.run import Budget, Run
from co_scientist.supervisor.supervisor import run_configuration

runner = CliRunner()

GATEWAY = """
[models.claude]
provider = "anthropic"
platform = "vertex"
project_id = "proj"
region = "eu"
model = "claude-opus-5-5"

[models.flash]
provider = "openai_compatible"
platform = "vertex"
project_id = "proj"
region = "{flash_region}"
model = "google/gemini-2.5-flash"

[agents]
default = "claude"

[agents.generation]
model = "flash"

[region_policy]
mode = "eu"
{allow}
"""

ALLOW = """
[[region_policy.allow]]
model = "google/gemini-2.5-flash"
location = "global"
reason = "approved for tests"
"""


def write(tmp_path: Path, flash_region: str, allow: str = "") -> Path:
    path = tmp_path / "co-scientist.toml"
    path.write_text(GATEWAY.format(flash_region=flash_region, allow=allow))
    return path


def invoke(tmp_path: Path, config: Path, *args: str) -> Any:
    base = ["--workspace", str(tmp_path / "ws"), "--json", "--config", str(config)]
    return runner.invoke(cli.app, [*base, *args])


def test_models_check_shows_region_per_agent(tmp_path: Path) -> None:
    result = invoke(tmp_path, write(tmp_path, "europe-west4"), "models", "check", "--no-ping")
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    rows = {r["agent"]: r for r in data["agents"]}
    assert rows["generation"]["location"] == "europe-west4"
    assert rows["generation"]["region"] == "eu"
    assert rows["reflection"]["location"] == "eu"
    assert data["region_problems"] == []


def test_models_check_refuses_non_eu_route_with_exit_5(tmp_path: Path) -> None:
    result = invoke(tmp_path, write(tmp_path, "global"), "models", "check", "--no-ping")
    assert result.exit_code == cli.EXIT_CAPABILITY
    data = json.loads(result.output)
    assert data["ok"] is False
    assert data["region_problems"] == [
        "region policy: profile 'flash' routes model 'google/gemini-2.5-flash' to non-EU "
        "location 'global'; add a [[region_policy.allow]] entry to permit it"
    ]
    rows = {r["agent"]: r for r in data["agents"]}
    assert rows["generation"]["region"] == "refused"


def test_allow_listed_route_is_accepted_and_marked(tmp_path: Path) -> None:
    result = invoke(tmp_path, write(tmp_path, "global", ALLOW), "models", "check", "--no-ping")
    assert result.exit_code == 0, result.output
    rows = {r["agent"]: r for r in json.loads(result.output)["agents"]}
    assert rows["generation"]["region"] == "non-eu (allow-listed)"


def test_run_start_refuses_a_route_the_policy_now_forbids(tmp_path: Path) -> None:
    # A run planned while the route was allow-listed is refused on start once the
    # administrator removes the entry: the deployment's current policy applies.
    allowed = load_config(write(tmp_path, "global", ALLOW))
    memory = SQLiteMemory(tmp_path / "ws" / "co-scientist.db")
    goal = ResearchGoal(text="g", safety_verdict=SafetyVerdict.ALLOWED, safety_reason="ok")
    memory.put(goal)
    run = Run(goal_id=goal.id, config=run_configuration(goal, allowed, Budget(max_iterations=1)))
    memory.put(run)
    memory.close()
    result = invoke(tmp_path, write(tmp_path, "global"), "run", "start", run.id)
    assert result.exit_code == cli.EXIT_CAPABILITY, result.output
    assert "non-EU location 'global'" in result.output
