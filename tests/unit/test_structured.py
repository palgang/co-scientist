import asyncio

import pytest
from pydantic import BaseModel, Field

from co_scientist.models.base import AgentName
from co_scientist.models.model_config import Capabilities, ModelProfile, ModelSettings
from co_scientist.models.telemetry import ModelCallRecord
from co_scientist.providers.base import (
    ModelProvider,
    ModelResponse,
    ProviderError,
    StopKind,
    ToolCall,
    ToolSpec,
)
from co_scientist.providers.fake import FakeModelProvider, RecordedResponse, Recording
from co_scientist.providers.registry import AgentLLM, InvalidOutputError
from co_scientist.providers.structured import extract_json, strict_schema


class Inner(BaseModel):
    score: int = Field(ge=1, le=5)


class Outer(BaseModel):
    name: str
    items: list[Inner]
    note: str | None = None


def test_strict_schema_inlines_and_closes() -> None:
    schema = strict_schema(Outer)
    assert "$defs" not in str(schema)
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == {"name", "items", "note"}
    item = schema["properties"]["items"]["items"]
    assert item["additionalProperties"] is False
    assert "minimum" not in item["properties"]["score"]


def test_extract_json_variants() -> None:
    assert extract_json('{"a": 1}') == {"a": 1}
    assert extract_json('Sure!\n```json\n{"a": 2}\n```') == {"a": 2}
    assert extract_json('Here: {"a": 3} hope that helps') == {"a": 3}
    with pytest.raises(ValueError):
        extract_json("no json here")


def make_llm(
    mode: str, responses: list[RecordedResponse]
) -> tuple[AgentLLM, FakeModelProvider, list[ModelCallRecord]]:
    profile = ModelProfile(
        name="p",
        provider="openai_compatible",
        model="m",
        base_url="http://h/v1",
        capabilities=Capabilities(structured_output=mode),
    )
    provider = FakeModelProvider(profile, [Recording(match="", responses=responses, cycle=False)])
    calls: list[ModelCallRecord] = []
    llm = AgentLLM(AgentName.REFLECTION, profile, provider, ModelSettings(), calls.append)
    return llm, provider, calls


async def test_native_mode_passes_schema() -> None:
    llm, provider, calls = make_llm(
        "native_json_schema",
        [RecordedResponse(json={"name": "x", "items": [{"score": 3}], "note": None})],
    )
    result = await llm.structured("sys", "user", Outer)
    assert result.value.items[0].score == 3
    assert provider.calls[0]["output"].mode == "native_json_schema"
    assert provider.calls[0]["system"] == "sys"
    assert calls[0].structured_output_mode == "native"


async def test_prompted_mode_adds_schema_to_prompt() -> None:
    llm, provider, _ = make_llm(
        "none", [RecordedResponse(text='```json\n{"name": "x", "items": []}\n```')]
    )
    result = await llm.structured("sys", "user", Outer)
    assert result.value.name == "x"
    assert provider.calls[0]["output"] is None
    assert "JSON schema" in provider.calls[0]["system"]


async def test_one_repair_attempt_then_success() -> None:
    llm, provider, calls = make_llm(
        "json_mode",
        [
            RecordedResponse(json={"name": "x", "items": [{"score": 9}]}),
            RecordedResponse(json={"name": "x", "items": [{"score": 4}]}),
        ],
    )
    result = await llm.structured("sys", "user", Outer)
    assert result.value.items[0].score == 4
    assert len(calls) == 2
    assert "could not be used" in provider.calls[1]["messages"][-1].text


async def test_repair_failure_raises_retryable() -> None:
    llm, _, _ = make_llm(
        "json_mode", [RecordedResponse(text="nope"), RecordedResponse(text="still nope")]
    )
    with pytest.raises(InvalidOutputError) as info:
        await llm.structured("sys", "user", Outer)
    assert info.value.retryable


class _ToolThenFail(ModelProvider):
    """Asks for a tool once, then fails. The tool takes longer than the failing call."""

    name = "openai_compatible"

    def __init__(self, profile: ModelProfile) -> None:
        self.profile = profile
        self.turns = 0

    @property
    def endpoint_host(self) -> str:
        return "h"

    async def complete(self, system, messages, tools, settings, output=None):  # type: ignore[no-untyped-def]
        self.turns += 1
        if self.turns == 1:
            return ModelResponse(
                stop=StopKind.TOOL_USE,
                tool_calls=[ToolCall(id="c1", name="slow", arguments={})],
            )
        raise ProviderError("upstream is down")


async def test_a_failed_call_is_not_charged_for_the_tool_time_before_it() -> None:
    profile = ModelProfile(
        name="p",
        provider="openai_compatible",
        model="m",
        base_url="http://h/v1",
        capabilities=Capabilities(structured_output="json_mode"),
    )
    provider = _ToolThenFail(profile)
    calls: list[ModelCallRecord] = []
    llm = AgentLLM(AgentName.REFLECTION, profile, provider, ModelSettings(), calls.append)

    async def slow(_: dict[str, object]) -> str:
        await asyncio.sleep(0.3)
        return "done"

    tool = ToolSpec(name="slow", description="takes its time")
    with pytest.raises(ProviderError):
        await llm.structured("sys", "user", Outer, tools=[tool], executors={"slow": slow})

    failed = [c for c in calls if c.error]
    assert len(failed) == 1
    # The tool slept 300ms; the failing attempt itself returned immediately.
    assert failed[0].duration_ms < 150
    assert failed[0].estimated_cost_usd is None
