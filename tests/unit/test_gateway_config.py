"""Gateway profiles, endpoint premium and the [region_policy] table (specs/002 T002, T003)."""

import pytest

from co_scientist.config import ConfigError, parse_config
from co_scientist.models.model_config import Pricing, ProviderName, RegionPolicy

CLAUDE_EU = {
    "provider": "anthropic",
    "platform": "vertex",
    "project_id": "p",
    "region": "eu",
    "model": "claude-opus-5-5",
}
GEMINI_EU = {
    "provider": "openai_compatible",
    "platform": "vertex",
    "project_id": "p",
    "region": "europe-west4",
    "model": "google/gemini-2.5-flash",
}


def parse(models: dict, policy: dict | None = None):  # type: ignore[no-untyped-def, type-arg]
    data: dict = {"models": models, "agents": {"default": next(iter(models))}}  # type: ignore[type-arg]
    if policy is not None:
        data["region_policy"] = policy
    return parse_config(data, "t.toml")


def test_vertex_platform_accepted_for_openai_compatible() -> None:
    cfg = parse({"g": GEMINI_EU})
    profile = cfg.profiles["g"]
    assert profile.provider == ProviderName.OPENAI_COMPATIBLE
    assert profile.platform == "vertex"
    assert profile.publisher == "google"


def test_anthropic_vertex_profile_has_anthropic_publisher() -> None:
    assert parse({"c": CLAUDE_EU}).profiles["c"].publisher == "anthropic"


def test_platform_still_refused_for_gemini_provider() -> None:
    with pytest.raises(ConfigError, match="platform"):
        parse({"x": {"provider": "gemini", "model": "m", "platform": "vertex"}})


@pytest.mark.parametrize("missing", ["project_id", "region"])
def test_gateway_profile_requires_project_and_region(missing: str) -> None:
    profile = {k: v for k, v in GEMINI_EU.items() if k != missing}
    with pytest.raises(ConfigError, match=missing):
        parse({"g": profile})


def test_gateway_profile_refuses_api_key_env() -> None:
    with pytest.raises(ConfigError, match="api_key_env"):
        parse({"g": {**GEMINI_EU, "api_key_env": "SOME_KEY"}})


def test_endpoint_premium_raises_cost() -> None:
    base = Pricing(input_per_mtok=4.0, output_per_mtok=20.0)
    premium = Pricing(input_per_mtok=4.0, output_per_mtok=20.0, endpoint_premium=0.10)
    assert base.cost(1_000_000, 0) == pytest.approx(4.0)
    assert premium.cost(1_000_000, 0) == pytest.approx(4.4)


def test_known_claude_price_is_kept_and_premium_can_be_added() -> None:
    cfg = parse(
        {
            "c": {
                **CLAUDE_EU,
                "pricing": {
                    "input_per_mtok": 4.0,
                    "output_per_mtok": 20.0,
                    "endpoint_premium": 0.1,
                },
            }
        }
    )
    pricing = cfg.profiles["c"].pricing
    assert pricing is not None and pricing.endpoint_premium == pytest.approx(0.1)


def test_no_region_policy_by_default() -> None:
    assert parse({"c": CLAUDE_EU}).region_policy is None


def test_region_policy_parsed() -> None:
    cfg = parse(
        {"c": CLAUDE_EU},
        {
            "mode": "eu",
            "eu_hosts": ["llm.internal.example.eu"],
            "extra_eu_locations": ["europe-west99"],
            "allow": [{"model": "meta/llama", "location": "us-central1", "reason": "approved"}],
        },
    )
    policy = cfg.region_policy
    assert isinstance(policy, RegionPolicy)
    assert policy.eu_hosts == ["llm.internal.example.eu"]
    assert policy.allow[0].model == "meta/llama"


def test_region_policy_allow_entry_needs_reason() -> None:
    with pytest.raises(ConfigError, match=r"region_policy.*reason"):
        parse({"c": CLAUDE_EU}, {"mode": "eu", "allow": [{"model": "m", "location": "us"}]})


def test_region_policy_unknown_key_refused() -> None:
    with pytest.raises(ConfigError, match=r"region_policy.*bypass"):
        parse({"c": CLAUDE_EU}, {"mode": "eu", "bypass": True})


def test_region_policy_only_eu_mode() -> None:
    with pytest.raises(ConfigError, match="region_policy"):
        parse({"c": CLAUDE_EU}, {"mode": "off"})


def test_gateway_base_url_refused_under_policy() -> None:
    with pytest.raises(ConfigError, match="base_url"):
        parse({"g": {**GEMINI_EU, "base_url": "https://elsewhere.example/v1"}}, {"mode": "eu"})
