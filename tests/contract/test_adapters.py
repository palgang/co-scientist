"""The same contract runs against every adapter, over real HTTP to local stub servers."""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest
from pydantic import BaseModel

from co_scientist.config import parse_config
from co_scientist.models.base import AgentName
from co_scientist.models.model_config import ModelSettings
from co_scientist.providers.base import Message, ProviderError, StopKind, ToolSpec
from co_scientist.providers.registry import AgentLLM, ProviderRegistry
from tests.fixtures.scripted import Reply, ScriptedScientist
from tests.fixtures.stub_servers import StubServer, embed_text, stub_server


class Verdict(BaseModel):
    allowed: bool
    reason: str


@pytest.fixture(params=["anthropic", "openai_compatible"])
def adapter(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[str, StubServer, ProviderRegistry]]:
    monkeypatch.setenv("STUB_KEY", "test-key")
    protocol = request.param
    with stub_server(ScriptedScientist(), protocol) as server:
        base = server.url if protocol == "anthropic" else server.url + "/v1"
        cfg = parse_config(
            {
                "models": {
                    "m": {
                        "provider": protocol,
                        "model": "stub-model",
                        "base_url": base,
                        "api_key_env": "STUB_KEY",
                    }
                },
                "agents": {"default": "m"},
            },
            "t",
        )
        yield protocol, server, ProviderRegistry(cfg.profiles)


async def test_text_turn_and_usage(adapter: tuple[str, StubServer, ProviderRegistry]) -> None:
    _, server, registry = adapter
    provider = registry.get("m")
    response = await provider.complete(
        "ping", [Message(role="user", text="hi")], [], ModelSettings(max_tokens=50), None
    )
    assert response.text == "OK"
    assert response.stop == StopKind.END
    assert response.usage.input_tokens > 0 and response.usage.output_tokens > 0
    assert provider.endpoint_host == "127.0.0.1"
    headers = {k.lower(): v for k, v in server.requests[0]["headers"].items()}
    assert (
        headers.get("x-api-key") == "test-key" or headers.get("authorization") == "Bearer test-key"
    )
    await registry.aclose()


async def test_structured_output_and_tool_loop(
    adapter: tuple[str, StubServer, ProviderRegistry],
) -> None:
    protocol, server, registry = adapter
    calls: list = []  # type: ignore[type-arg]
    llm = AgentLLM(
        AgentName.SAFETY,
        registry.profiles["m"],
        registry.get("m"),
        ModelSettings(effort="high"),
        calls.append,
    )
    result = await llm.structured("You are the safety screening agent.", "go", Verdict)
    assert result.value.allowed is True
    body = server.requests[-1]["body"]
    if protocol == "anthropic":
        assert body["output_config"]["format"]["type"] == "json_schema"
        assert body["output_config"]["effort"] == "high"
    else:
        assert body["response_format"] == {"type": "json_object"}  # adapter default: json_mode
        assert "effort" in calls[-1].dropped_settings

    # client-side tool loop: the scripted generation agent calls literature_search first
    searched: list[str] = []

    async def search(args: dict) -> str:  # type: ignore[type-arg]
        searched.append(args["query"])
        return json.dumps([{"source_id": "src_1", "title": "t", "url": "https://x"}])

    class Out(BaseModel):
        hypotheses: list[dict]  # type: ignore[type-arg]

    spec = ToolSpec(
        name="literature_search",
        description="d",
        parameters={
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    )
    gen = AgentLLM(
        AgentName.GENERATION,
        registry.profiles["m"],
        registry.get("m"),
        ModelSettings(),
        calls.append,
    )
    out = await gen.structured(
        "You are the generation agent. Propose 2 new hypotheses.",
        "go",
        Out,
        [spec],
        {"literature_search": search},
    )
    assert searched == ["membrane transport"]
    assert len(out.value.hypotheses) == 2
    assert out.value.hypotheses[0]["citations"][0] == "src_1"
    assert len(out.responses) == 2
    await registry.aclose()


async def test_refusal_is_surfaced(adapter: tuple[str, StubServer, ProviderRegistry]) -> None:
    _, server, registry = adapter
    server.scientist.reply = lambda *a, **k: Reply("", stop="refusal")  # type: ignore[method-assign]
    response = await registry.get("m").complete(
        "x", [Message(role="user", text="hi")], [], ModelSettings(), None
    )
    assert response.stop == StopKind.REFUSAL
    await registry.aclose()


async def test_connection_error_is_retryable() -> None:
    cfg = parse_config(
        {
            "models": {
                "m": {
                    "provider": "openai_compatible",
                    "model": "x",
                    "base_url": "http://127.0.0.1:9/v1",
                }
            },
            "agents": {"default": "m"},
        },
        "t",
    )
    provider = ProviderRegistry(cfg.profiles).get("m")
    provider._client = provider._client.with_options(max_retries=0)  # type: ignore[attr-defined]
    with pytest.raises(ProviderError) as info:
        await provider.complete("x", [Message(role="user", text="hi")], [], ModelSettings(), None)
    assert info.value.retryable


async def test_embeddings_over_openai_protocol() -> None:
    with stub_server(ScriptedScientist(), "openai") as server:
        cfg = parse_config(
            {
                "models": {
                    "c": {
                        "provider": "openai_compatible",
                        "model": "x",
                        "base_url": server.url + "/v1",
                    },
                    "e": {
                        "provider": "openai_compatible",
                        "model": "bge",
                        "kind": "embedding",
                        "base_url": server.url + "/v1",
                    },
                },
                "agents": {"default": "c", "embedding": "e"},
            },
            "t",
        )
        response = await ProviderRegistry(cfg.profiles).get("e").embed(["ab", "abcd"])
        assert response.vectors == [embed_text("ab"), embed_text("abcd")]
        assert response.vectors[0] != response.vectors[1]
        assert response.usage.input_tokens == 1
