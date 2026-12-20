"""Both Vertex routes against a local stub gateway (specs/002 T017, T018)."""

from __future__ import annotations

from collections.abc import Iterator

import anthropic
import pytest

from co_scientist.models.model_config import ModelProfile, ModelSettings
from co_scientist.providers.anthropic_provider import AnthropicProvider
from co_scientist.providers.base import Message, ToolSpec
from co_scientist.providers.openai_compatible import OpenAICompatibleProvider
from tests.fixtures.scripted import ScriptedScientist
from tests.fixtures.stub_servers import StubServer, stub_server


class StaticTokens:
    def __init__(self) -> None:
        self.issued = 0

    async def token(self) -> str:
        self.issued += 1
        return f"tok-{self.issued}"


@pytest.fixture
def gateway() -> Iterator[StubServer]:
    with stub_server(ScriptedScientist(), "openai_compatible") as server:
        yield server


def headers(request: dict) -> dict[str, str]:  # type: ignore[type-arg]
    return {k.lower(): v for k, v in request["headers"].items()}


async def test_openai_route_uses_openapi_path_bearer_token_and_publisher_model(
    gateway: StubServer,
) -> None:
    profile = ModelProfile(
        name="flash",
        provider="openai_compatible",  # type: ignore[arg-type]
        platform="vertex",
        project_id="proj",
        region="europe-west4",
        model="google/gemini-2.5-flash",
        base_url=gateway.url + "/v1",
    )
    tokens = StaticTokens()
    provider = OpenAICompatibleProvider(profile, token_source=tokens)
    response = await provider.complete(
        "ping", [Message(role="user", text="hi")], [], ModelSettings(max_tokens=20), None
    )
    await provider.complete(
        "ping", [Message(role="user", text="hi")], [], ModelSettings(max_tokens=20), None
    )
    assert response.text == "OK"
    first, second = gateway.requests
    assert first["path"] == (
        "/v1/projects/proj/locations/europe-west4/endpoints/openapi/chat/completions"
    )
    assert first["body"]["model"] == "google/gemini-2.5-flash"
    assert headers(first)["authorization"] == "Bearer tok-1"
    assert headers(second)["authorization"] == "Bearer tok-2"  # asked again on every call
    assert provider.endpoint_host == "127.0.0.1"
    await provider.aclose()


def test_openai_route_without_base_url_targets_the_vertex_host() -> None:
    profile = ModelProfile(
        name="flash",
        provider="openai_compatible",  # type: ignore[arg-type]
        platform="vertex",
        project_id="proj",
        region="eu",
        model="google/gemini-2.5-flash",
    )
    provider = OpenAICompatibleProvider(profile, token_source=StaticTokens())
    assert provider.endpoint_host == "aiplatform.eu.rep.googleapis.com"


async def test_claude_route_drops_web_fetch_on_vertex(gateway: StubServer) -> None:
    profile = ModelProfile(
        name="claude",
        provider="anthropic",  # type: ignore[arg-type]
        platform="vertex",
        project_id="proj",
        region="eu",
        model="claude-opus-5-5",
    )
    client = anthropic.AsyncAnthropicVertex(
        region="eu", project_id="proj", access_token="tok", base_url=gateway.url + "/v1"
    )
    provider = AnthropicProvider(profile, client=client)
    tools = [
        ToolSpec(name="web_search", description="search", builtin="web_search"),
        ToolSpec(name="web_fetch", description="fetch", builtin="web_fetch"),
    ]
    response = await provider.complete(
        "ping", [Message(role="user", text="hi")], tools, ModelSettings(max_tokens=20), None
    )
    request = gateway.requests[0]
    assert request["path"] == (
        "/v1/projects/proj/locations/eu/publishers/anthropic/models/claude-opus-5-5:streamRawPredict"
    )
    sent = [t["name"] for t in request["body"].get("tools", [])]
    assert sent == ["web_search"]
    assert "builtin_tools:web_fetch" in response.dropped_settings
    assert provider.endpoint_host == "aiplatform.eu.rep.googleapis.com"
    await provider.aclose()
