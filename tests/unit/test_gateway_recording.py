"""Per-call recording of route, region and cost for gateway calls (specs/002 T022)."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from co_scientist.models.base import AgentName
from co_scientist.models.model_config import (
    ModelKind,
    ModelProfile,
    ModelSettings,
    Pricing,
    RegionPolicy,
)
from co_scientist.models.telemetry import ModelCallRecord
from co_scientist.providers.base import ModelResponse, ProviderError, Usage
from co_scientist.providers.fake import FakeModelProvider
from co_scientist.providers.region_policy import RegionClass
from co_scientist.providers.registry import AgentLLM, EmbeddingClient


class Answer(BaseModel):
    ok: bool


def gateway(region: str, pricing: Pricing | None = None, kind: str = "chat") -> ModelProfile:
    return ModelProfile(
        name="g",
        provider="openai_compatible",  # type: ignore[arg-type]
        platform="vertex",
        project_id="p",
        region=region,
        model="google/gemini-2.5-flash",
        kind=kind,  # type: ignore[arg-type]
        pricing=pricing,
    )


def llm_for(
    profile: ModelProfile,
    responder,  # type: ignore[no-untyped-def]
    calls: list[ModelCallRecord],
    policy: RegionPolicy | None = None,
) -> AgentLLM:
    return AgentLLM(
        agent=AgentName.GENERATION,
        profile=profile,
        provider=FakeModelProvider(profile, responder=responder),
        settings=profile.defaults,
        recorder=calls.append,
        region_policy=policy,
    )


def reply(model: str = "gemini-2.5-flash-002", usage: Usage | None = None, reported: bool = True):  # type: ignore[no-untyped-def]
    def responder(*_args, **_kwargs) -> ModelResponse:  # type: ignore[no-untyped-def]
        return ModelResponse(
            text='{"ok": true}',
            usage=usage or Usage(input_tokens=1_000_000, output_tokens=0),
            model=model,
            usage_reported=reported,
        )

    return responder


async def test_call_records_route_region_and_served_model() -> None:
    calls: list[ModelCallRecord] = []
    price = Pricing(input_per_mtok=1.0, output_per_mtok=1.0, endpoint_premium=0.1)
    llm = llm_for(gateway("europe-west4", price), reply(), calls, RegionPolicy())
    await llm.structured("s", "u", Answer)
    (call,) = calls
    assert call.publisher == "google"
    assert call.requested_model == "google/gemini-2.5-flash"
    assert call.model == "gemini-2.5-flash-002"
    assert call.location == "europe-west4"
    assert call.region_class == RegionClass.EU
    assert call.usage_reported is True
    assert call.estimated_cost_usd == pytest.approx(1.1)


async def test_unknown_price_stays_unknown() -> None:
    calls: list[ModelCallRecord] = []
    await llm_for(gateway("eu"), reply(), calls).structured("s", "u", Answer)
    assert calls[0].estimated_cost_usd is None


async def test_unreported_usage_is_charged_a_conservative_estimate() -> None:
    """An endpoint that omits usage must still count against the run budget (Principle VI)."""
    calls: list[ModelCallRecord] = []
    price = Pricing(input_per_mtok=1.0, output_per_mtok=1.0)
    profile = gateway("eu", price).model_copy(update={"defaults": ModelSettings(max_tokens=1000)})
    llm = llm_for(profile, reply(usage=Usage(), reported=False), calls)
    await llm.structured("s" * 3000, "u" * 3000, Answer)
    (call,) = calls
    assert call.usage_reported is False
    assert call.output_tokens == 1000  # the most the call could have produced
    assert call.input_tokens >= 2000  # at least one token per three characters sent
    assert call.estimated_cost_usd == pytest.approx((call.input_tokens + 1000) / 1_000_000)


async def test_unreported_usage_without_a_price_still_counts_tokens() -> None:
    calls: list[ModelCallRecord] = []
    await llm_for(gateway("eu"), reply(usage=Usage(), reported=False), calls).structured(
        "s", "u", Answer
    )
    assert calls[0].estimated_cost_usd is None
    assert calls[0].output_tokens > 0


async def test_allow_listed_non_eu_call_is_marked_non_eu() -> None:
    calls: list[ModelCallRecord] = []
    policy = RegionPolicy.model_validate(
        {"allow": [{"model": "google/gemini-2.5-flash", "location": "us-central1", "reason": "ok"}]}
    )
    await llm_for(gateway("us-central1"), reply(), calls, policy).structured("s", "u", Answer)
    assert calls[0].region_class == RegionClass.NON_EU


async def test_failed_call_records_route_too() -> None:
    calls: list[ModelCallRecord] = []

    def failing(*_args, **_kwargs) -> ModelResponse:  # type: ignore[no-untyped-def]
        raise ProviderError("quota", retryable=False)

    with pytest.raises(ProviderError):
        await llm_for(gateway("eu"), failing, calls).structured("s", "u", Answer)
    assert calls[0].location == "eu" and calls[0].error


async def test_non_gateway_without_policy_has_no_region_class() -> None:
    calls: list[ModelCallRecord] = []
    local = ModelProfile(
        name="l",
        provider="openai_compatible",
        model="llama",
        base_url="http://gpu:8000/v1",  # type: ignore[arg-type]
    )
    await llm_for(local, reply(), calls).structured("s", "u", Answer)
    assert calls[0].location == "gpu"
    assert calls[0].region_class is None
    assert calls[0].publisher is None


async def test_embedding_calls_record_route() -> None:
    calls: list[ModelCallRecord] = []
    profile = gateway("eu", kind=ModelKind.EMBEDDING.value)
    client = EmbeddingClient(
        agent=AgentName.PROXIMITY,
        profile=profile,
        provider=FakeModelProvider(profile),
        recorder=calls.append,
    )
    await client.embed(["a"])
    assert calls[0].location == "eu" and calls[0].region_class == RegionClass.EU


async def test_usage_less_endpoint_still_exhausts_the_cost_budget() -> None:
    """Calls to an endpoint that never reports usage still stop the run at its cost limit."""
    from co_scientist.models.run import Budget
    from co_scientist.supervisor.budget import BudgetTracker

    tracker = BudgetTracker(Budget(max_cost_usd=0.002))
    price = Pricing(input_per_mtok=1.0, output_per_mtok=1.0)
    profile = gateway("eu", price).model_copy(update={"defaults": ModelSettings(max_tokens=1000)})

    def charge(call: ModelCallRecord) -> None:
        tracker.record(call.input_tokens + call.output_tokens, call.estimated_cost_usd)

    llm = AgentLLM(
        agent=AgentName.GENERATION,
        profile=profile,
        provider=FakeModelProvider(profile, responder=reply(usage=Usage(), reported=False)),
        settings=profile.defaults,
        recorder=charge,
    )
    assert tracker.exhausted() is None
    for _ in range(2):
        await llm.structured("s", "u", Answer)
    assert tracker.exhausted() is not None
