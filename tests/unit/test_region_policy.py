"""Region classification and enforcement (specs/002 T008 to T010)."""

import pytest

from co_scientist.config import apply_overrides, parse_config
from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal
from co_scientist.models.model_config import ModelProfile, RegionPolicy
from co_scientist.models.run import Budget
from co_scientist.providers.fake import FakeModelProvider
from co_scientist.providers.region_policy import (
    EU_LOCATIONS,
    RegionClass,
    RegionPolicyError,
    classify,
    policy_problems,
)
from co_scientist.providers.registry import (
    CapabilityError,
    ProviderRegistry,
    check_capabilities,
)
from co_scientist.supervisor.supervisor import run_configuration


def vertex(model: str, region: str, provider: str = "openai_compatible") -> ModelProfile:
    return ModelProfile(
        name="p",
        provider=provider,  # type: ignore[arg-type]
        platform="vertex",
        project_id="proj",
        region=region,
        model=model,
    )


POLICY = RegionPolicy(mode="eu")


@pytest.mark.parametrize("location", ["eu", *sorted(EU_LOCATIONS)])
def test_eu_locations_are_eu(location: str) -> None:
    route = classify(vertex("google/gemini", location), POLICY)
    assert route.region_class == RegionClass.EU
    assert route.allowed


@pytest.mark.parametrize(
    "location", ["global", "us", "us-central1", "europe-west2", "europe-west6", "europe-west99"]
)
def test_other_locations_are_non_eu_and_refused(location: str) -> None:
    route = classify(vertex("google/gemini", location), POLICY)
    assert route.region_class == RegionClass.NON_EU
    assert not route.allowed


def test_extra_eu_locations_extend_the_list() -> None:
    policy = RegionPolicy(mode="eu", extra_eu_locations=["europe-west99"])
    assert classify(vertex("m/x", "europe-west99"), policy).region_class == RegionClass.EU


def test_claude_eu_multi_region() -> None:
    route = classify(vertex("claude-opus-5-5", "eu", "anthropic"), POLICY)
    assert route.publisher == "anthropic"
    assert route.location == "eu"
    assert route.allowed


def test_allow_entry_matches_model_and_location_exactly() -> None:
    policy = RegionPolicy.model_validate(
        {
            "mode": "eu",
            "allow": [{"model": "meta/llama", "location": "us-central1", "reason": "ok"}],
        }
    )
    assert classify(vertex("meta/llama", "us-central1"), policy).allowed
    assert not classify(vertex("meta/llama", "us-east5"), policy).allowed
    assert not classify(vertex("meta/llama-2", "us-central1"), policy).allowed


def test_non_gateway_profile_classified_by_host() -> None:
    local = ModelProfile(
        name="l", provider="openai_compatible", model="llama", base_url="http://gpu.lab.eu:8000/v1"
    )
    assert not classify(local, POLICY).allowed
    policy = RegionPolicy(mode="eu", eu_hosts=["gpu.lab.eu"])
    route = classify(local, policy)
    assert route.region_class == RegionClass.EU and route.location == "gpu.lab.eu"


def test_direct_anthropic_without_base_url_is_non_eu() -> None:
    direct = ModelProfile(name="d", provider="anthropic", model="claude-opus-5-5")
    route = classify(direct, POLICY)
    assert route.location == "api.anthropic.com"
    assert not route.allowed


def test_no_policy_classifies_without_refusing() -> None:
    route = classify(vertex("google/gemini", "global"), None)
    assert route.region_class == RegionClass.NON_EU
    assert route.allowed


MODELS = {
    "claude": {
        "provider": "anthropic",
        "platform": "vertex",
        "project_id": "p",
        "region": "eu",
        "model": "claude-opus-5-5",
    },
    "unused-global": {
        "provider": "openai_compatible",
        "platform": "vertex",
        "project_id": "p",
        "region": "global",
        "model": "google/gemini-2.5-pro",
    },
}


def app_with_policy(policy: dict | None = None):  # type: ignore[no-untyped-def, type-arg]
    data: dict = {"models": MODELS, "agents": {"default": "claude"}}  # type: ignore[type-arg]
    data["region_policy"] = policy or {"mode": "eu"}
    return parse_config(data, "t.toml")


def test_policy_problems_name_profile_model_and_location_even_if_unused() -> None:
    app = app_with_policy()
    problems = policy_problems(app.profiles, app.region_policy)
    assert problems == [
        "region policy: profile 'unused-global' routes model 'google/gemini-2.5-pro' to non-EU "
        "location 'global'; add a [[region_policy.allow]] entry to permit it"
    ]


def test_check_capabilities_refuses_on_policy() -> None:
    app = app_with_policy()
    config = run_configuration(ResearchGoal(text="g"), app, Budget(max_iterations=1))
    with pytest.raises(CapabilityError, match="unused-global"):
        check_capabilities(config, app.region_policy)
    check_capabilities(config)  # no policy given: unchanged behaviour


def test_allow_listed_profile_passes() -> None:
    app = app_with_policy(
        {
            "mode": "eu",
            "allow": [{"model": "google/gemini-2.5-pro", "location": "global", "reason": "ok"}],
        }
    )
    config = run_configuration(ResearchGoal(text="g"), app, Budget(max_iterations=1))
    check_capabilities(config, app.region_policy)


def test_registry_refuses_before_building_provider() -> None:
    app = app_with_policy()
    built: list[str] = []

    def factory(profile: ModelProfile) -> FakeModelProvider:
        built.append(profile.name)
        return FakeModelProvider(profile)

    registry = ProviderRegistry(app.profiles, factory, region_policy=app.region_policy)
    registry.get("claude")
    with pytest.raises(RegionPolicyError, match="unused-global"):
        registry.get("unused-global")
    assert built == ["claude"]


def test_model_override_is_checked_against_the_policy() -> None:
    app = apply_overrides(app_with_policy(), [f"{AgentName.GENERATION.value}=unused-global"])
    assert app.region_policy is not None
    config = run_configuration(ResearchGoal(text="g"), app, Budget(max_iterations=1))
    with pytest.raises(CapabilityError, match="non-EU"):
        check_capabilities(config, app.region_policy)
