"""Per-call recording of route, region and cost for gateway calls (specs/002 T022)."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from co_scientist.models.base import AgentName
from co_scientist.models.model_config import ModelKind, ModelProfile, Pricing, RegionPolicy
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


async def test_unreported_usage_is_unpriced_even_with_a_price() -> None:
    calls: list[ModelCallRecord] = []
    price = Pricing(input_per_mtok=1.0, output_per_mtok=1.0)
    llm = llm_for(gateway("eu", price), reply(usage=Usage(), reported=False), calls)
    await llm.structured("s", "u", Answer)
    assert calls[0].usage_reported is False
    assert calls[0].estimated_cost_usd is None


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
