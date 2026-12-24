"""Gemini models offered without a configuration entry (specs/009 US6, T023)."""

from __future__ import annotations

from typing import Any

import pytest

from co_scientist import gemini_catalogue, model_choice
from co_scientist.config import AppConfig, parse_config
from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal
from co_scientist.models.model_config import StructuredOutputMode
from co_scientist.models.run import Budget
from co_scientist.providers.region_policy import classify
from co_scientist.supervisor.supervisor import run_configuration

GEMINI = {
    "provider": "openai_compatible",
    "platform": "vertex",
    "project_id": "team-proj",
    "region": "eu",
    "model": "google/gemini-3.7-flash",
}
CLAUDE = {
    "provider": "anthropic",
    "platform": "vertex",
    "project_id": "claude-proj",
    "region": "global",
    "model": "claude-opus-5-5",
}
DIRECT = {"provider": "anthropic", "model": "claude-opus-5-5"}


def config(models: dict[str, Any], default: str | None = None, **extra: Any) -> AppConfig:
    agents = {"default": default or next(iter(models))}
    return parse_config({"models": models, "agents": agents, **extra}, "t")


def test_the_current_gemini_chat_models_are_listed_once() -> None:
    ids = [e.id for e in gemini_catalogue.entries()]
    assert len(ids) == len(set(ids))
    assert {
        "gemini-4-argon",
        "gemini-4-carbon",
        "gemini-4-neon",
        "gemini-4-hydrogen",
        "gemini-helium",
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.1-pro-preview",
    } <= set(ids)
    unsuitable = ("image", "live", "tts", "embedding", "robotics", "cyber", "omni", "2.5", "2.0")
    assert not [i for i in ids if any(word in i for word in unsuitable)]


def test_every_entry_becomes_a_usable_profile_in_the_deployments_project() -> None:
    cfg = config({"flash": GEMINI})
    offered = model_choice.eligible(cfg)
    assert len(offered) == len(gemini_catalogue.entries())  # flash stands for its own entry
    for name, profile in offered.items():
        assert profile.name == name and profile.project_id == "team-proj"
        assert model_choice.is_gemini(profile)
        if name != "flash":
            assert profile.model == f"google/{name}"
            assert profile.capabilities.structured_output == StructuredOutputMode.JSON_MODE
            assert profile.capabilities.tool_calling
            assert profile.pricing is not None
    everyone = {a.value: "gemini-4-neon" for a in model_choice.ASSIGNABLE}
    assert model_choice.check(cfg, everyone, ["gemini-4-neon"]) == []


def test_a_configured_profile_stands_for_its_model() -> None:
    offered = model_choice.eligible(config({"flash": GEMINI}))
    assert offered["flash"].model == "google/gemini-3.7-flash"
    assert "gemini-3.7-flash" not in offered


def test_a_configured_profile_keeps_its_name() -> None:
    taken = {**GEMINI, "model": "google/gemini-custom"}
    offered = model_choice.eligible(config({"gemini-4-neon": taken}))
    assert offered["gemini-4-neon"].model == "google/gemini-custom"


def test_without_a_vertex_profile_there_is_no_project_to_use() -> None:
    direct = {"provider": "gemini", "model": "gemini-3.8-flash"}
    assert list(model_choice.eligible(config({"opus": DIRECT, "g": direct}))) == ["g"]
    assert model_choice.eligible(config({"opus": DIRECT})) == {}


def test_a_profile_with_its_own_endpoint_is_not_borrowed_from() -> None:
    """The catalogue would otherwise bypass the proxy the deployment set up."""
    proxied = {**GEMINI, "base_url": "https://proxy.example/v1"}
    assert list(model_choice.eligible(config({"flash": proxied}))) == ["flash"]


@pytest.mark.parametrize(
    ("models", "default", "project"),
    [
        ({"opus": CLAUDE, "flash": GEMINI}, "opus", "claude-proj"),
        ({"opus": DIRECT, "sonnet": CLAUDE, "flash": GEMINI}, "opus", "team-proj"),
        ({"opus": DIRECT, "sonnet": CLAUDE}, "opus", "claude-proj"),
    ],
)
def test_which_project_is_used(models: dict[str, Any], default: str, project: str) -> None:
    offered = model_choice.eligible(config(models, default))
    assert offered["gemini-4-neon"].project_id == project


@pytest.mark.parametrize(
    ("region", "model", "expected", "premium"),
    [
        ("eu", "gemini-4-neon", "eu", 0.10),
        ("us", "gemini-4-neon", "us", 0.10),
        ("global", "gemini-4-neon", "global", 0.0),
        ("europe-west4", "gemini-4-neon", "eu", 0.10),
        ("eu", "gemini-3.1-pro-preview", "global", 0.0),
        ("eu", "gemini-helium", "global", 0.0),
    ],
)
def test_where_a_model_is_called(region: str, model: str, expected: str, premium: float) -> None:
    profile = model_choice.eligible(config({"flash": {**GEMINI, "region": region}}))[model]
    assert profile.region == expected
    assert profile.pricing is not None and profile.pricing.endpoint_premium == premium


def test_what_to_know_first_is_part_of_the_description() -> None:
    cfg = config({"flash": GEMINI})
    offered = model_choice.eligible(cfg)
    seen = {n: str(model_choice.describe(p)["capabilities"]) for n, p in offered.items()}
    assert "preview" in seen["gemini-3.1-pro-preview"]
    assert "processed outside the EU" in seen["gemini-3.1-pro-preview"]
    assert "outside the EU" not in seen["gemini-4-neon"]
    assert "verified by Google" in seen["gemini-helium"]
    assert "retires 28 January 2027" in seen["flash"], "also for a configured profile"
    assert "team-proj" not in str(seen)


def test_the_region_policy_withholds_models_not_served_in_the_eu() -> None:
    cfg = config({"flash": GEMINI}, region_policy={"mode": "eu"})
    offered = model_choice.eligible(cfg)
    assert "gemini-4-neon" in offered
    assert all(classify(p, cfg.region_policy).allowed for p in offered.values())
    refused = model_choice.outside_policy(cfg)
    assert refused == ["gemini-helium", "gemini-3.1-pro-preview", "gemini-3-flash-preview"]
    assert not set(refused) & set(offered)
    assert model_choice.outside_policy(config({"flash": GEMINI})) == []


def test_an_allow_entry_of_the_policy_admits_a_model() -> None:
    entry = {"model": "google/gemini-helium", "location": "us", "reason": "approved"}
    cfg = config({"flash": GEMINI}, region_policy={"mode": "eu", "allow": [entry]})
    assert model_choice.eligible(cfg)["gemini-helium"].region == "us"
    assert "gemini-helium" not in model_choice.outside_policy(cfg)


def test_a_run_gets_only_the_models_chosen_for_it() -> None:
    cfg = config({"flash": GEMINI})
    updated = model_choice.apply(cfg, {"generation": "gemini-4-neon", "ranking": "flash"})
    run = run_configuration(ResearchGoal(text="g"), updated, Budget(max_iterations=1))
    assert set(run.profiles) == {"flash", "gemini-4-neon"}
    assert updated.model_for(AgentName.GENERATION) == "gemini-4-neon"
    assert updated.model_for(AgentName.SAFETY) == "flash"
    assert set(cfg.profiles) == {"flash"}, "the deployment's configuration is untouched"
    assert set(model_choice.apply(cfg, {}).profiles) == {"flash"}
