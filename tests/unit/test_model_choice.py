"""The shared rules for per-run model choices (specs/009 T001)."""

from __future__ import annotations

from typing import Any

import pytest

from co_scientist import model_choice
from co_scientist.config import AppConfig, parse_config
from co_scientist.models.base import AgentName

VERTEX = {
    "provider": "openai_compatible",
    "platform": "vertex",
    "project_id": "secret-proj",
    "region": "europe-west4",
}
MODELS: dict[str, Any] = {
    "opus": {"provider": "anthropic", "model": "claude-opus-5-5"},
    "flash": {**VERTEX, "model": "google/gemini-2.5-flash"},
    "pro": {
        "provider": "gemini",
        "model": "gemini-3-pro",
        "pricing": {"input_per_mtok": 1.0, "output_per_mtok": 2.0},
    },
    "tiny": {
        **VERTEX,
        "model": "google/gemini-nano",
        "capabilities": {"context_window": 4096},
    },
    "gemma": {**VERTEX, "model": "google/gemma-3"},
    "llama": {**VERTEX, "model": "meta/gemini-lookalike"},
    "embed": {**VERTEX, "model": "google/gemini-embedding-001", "kind": "embedding"},
}
ALLOWED = ["flash", "pro", "tiny"]


def config(**extra: Any) -> AppConfig:
    return parse_config({"models": MODELS, "agents": {"default": "opus"}, **extra}, "t")


def problems(models: dict[str, str], cfg: AppConfig | None = None, **kwargs: Any) -> dict[str, str]:
    kwargs.setdefault("allowed", ALLOWED)
    return {p.agent: p.message for p in model_choice.check(cfg or config(), models, **kwargs)}


def test_every_agent_but_safety_is_assignable() -> None:
    assert [a.value for a in model_choice.ASSIGNABLE] == [
        "supervisor",
        "generation",
        "reflection",
        "ranking",
        "proximity",
        "evolution",
        "meta_review",
    ]


def test_only_gemini_chat_profiles_are_eligible() -> None:
    eligible = model_choice.eligible(config())  # the catalogue: test_gemini_catalogue.py
    assert set(eligible) & set(MODELS) == {"flash", "pro", "tiny"}
    assert all(model_choice.is_gemini(p) for p in eligible.values())


def test_selectable_ignores_allowed_names_the_deployment_does_not_offer() -> None:
    assert list(model_choice.selectable(config(), ["flash", "gone", "opus"])) == ["flash"]


def test_what_members_see_of_a_model() -> None:
    seen = model_choice.describe(config().profiles["flash"])
    assert set(seen) == {"name", "label", "capabilities", "price_known"}
    assert (seen["name"], seen["label"], seen["price_known"]) == (
        "flash",
        "gemini-2.5-flash",
        False,
    )
    assert "secret-proj" not in str(seen)
    assert model_choice.describe(config().profiles["pro"])["price_known"] is True


def test_a_valid_choice_has_no_problems() -> None:
    assert problems({}) == {}
    assert problems({a.value: "flash" for a in model_choice.ASSIGNABLE}) == {}


@pytest.mark.parametrize("agent", ["embedding", "similarity", "default", "nobody"])
def test_unknown_agents_are_named(agent: str) -> None:
    found = problems({agent: "flash"})
    assert found[agent].startswith("unknown agent; valid: supervisor, generation")
    assert "safety" not in found[agent]


def test_safety_is_never_assignable() -> None:
    for allowed in (ALLOWED, None):
        found = problems({"safety": "flash"}, allowed=allowed)
        assert "safety screen always uses the deployment's model" in found["safety"]


@pytest.mark.parametrize("profile", ["opus", "gemma", "missing"])
def test_models_off_the_list_are_refused(profile: str) -> None:
    allowed = [*ALLOWED, "gemma", "missing"]  # listed, but not (or no longer) eligible
    found = problems({"generation": profile, "ranking": "flash"}, allowed=allowed)
    assert found == {"generation": f"{profile!r} is not one of the allowed models"}


def test_an_empty_list_allows_nothing() -> None:
    assert "generation" in problems({"generation": "flash"}, allowed=[])


def test_without_a_deployment_any_known_chat_profile_may_be_chosen() -> None:
    assert problems({"generation": "llama"}, allowed=None) == {}
    assert problems({"generation": "missing"}, allowed=None) == {
        "generation": "unknown model 'missing'"
    }
    assert "embedding model" in problems({"generation": "embed"}, allowed=None)["generation"]


def test_a_missing_capability_names_the_agent_and_the_reason() -> None:
    found = model_choice.check(config(), {"ranking": "tiny"}, ALLOWED)
    assert [p.agent for p in found] == ["ranking"]
    assert "context window 4096 is below the minimum" in found[0].message
    assert found[0].capability
    assert str(found[0]) == f"ranking: {found[0].message}"


def test_search_without_a_fallback_is_a_capability_problem() -> None:
    cfg = config(literature={"source": "builtin", "fallback": "none"})
    found = problems({"generation": "flash", "ranking": "flash"}, cfg)
    assert list(found) == ["generation"]
    assert "no built-in web search" in found["generation"]


def test_the_region_policy_is_applied_without_naming_the_location() -> None:
    cfg = config(region_policy={"mode": "eu", "eu_hosts": ["api.anthropic.com"]})
    found = model_choice.check(cfg, {"generation": "pro", "ranking": "flash"}, ALLOWED)
    assert [(p.agent, p.capability) for p in found] == [("generation", True)]
    assert found[0].message == "model 'pro' is outside the deployment's region policy"


def test_defaults_are_recorded_per_agent() -> None:
    cfg = parse_config(
        {"models": MODELS, "agents": {"default": "opus", "ranking": {"model": "flash"}}}, "t"
    )
    found = model_choice.defaults(cfg)
    assert found["ranking"] == "flash" and found["generation"] == "opus"
    assert "safety" not in found and len(found) == 7


def test_apply_keeps_the_agents_settings_and_the_safety_model() -> None:
    cfg = parse_config(
        {
            "models": MODELS,
            "agents": {"default": "opus", "generation": {"model": "opus", "max_tokens": 9000}},
        },
        "t",
    )
    updated = model_choice.apply(cfg, {"generation": "flash"})
    assert updated.model_for(AgentName.GENERATION) == "flash"
    assert updated.settings_for(AgentName.GENERATION).max_tokens == 9000
    assert updated.model_for(AgentName.SAFETY) == "opus"
    assert cfg.model_for(AgentName.GENERATION) == "opus"  # original untouched
