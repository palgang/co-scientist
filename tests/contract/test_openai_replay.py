"""OpenAI-compatible replay of provider-specific tool-call data (Gemini 3 thought signatures).

Gemini 3 on Vertex's OpenAI-compatible endpoint returns `extra_content` with a thought signature on
each tool call and rejects (HTTP 400) a follow-up turn that omits it. Reasoning tokens are billed
as output but are not always included in `completion_tokens`.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import openai

from co_scientist.models.model_config import ModelProfile, ModelSettings
from co_scientist.providers.base import Message, ToolResult, ToolSpec
from co_scientist.providers.openai_compatible import OpenAICompatibleProvider

SIGNATURE = {"google": {"thought_signature": "c2lnbmF0dXJl"}}


def provider(replies: list[dict[str, Any]], seen: list[dict[str, Any]]) -> OpenAICompatibleProvider:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=replies[len(seen) - 1])

    client = openai.AsyncOpenAI(
        api_key="test",
        base_url="http://stub.local/v1",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    profile = ModelProfile(
        name="g",
        provider="openai_compatible",
        model="google/gemini-3.7-flash",
        base_url="http://stub.local/v1",
        capabilities={"tool_calling": True, "structured_output": "json_mode"},
    )
    return OpenAICompatibleProvider(profile, client=client)


def completion(
    message: dict[str, Any], usage: dict[str, Any], finish: str = "stop"
) -> dict[str, Any]:
    return {
        "id": "c",
        "object": "chat.completion",
        "created": 0,
        "model": "google/gemini-3.7-flash",
        "choices": [{"index": 0, "message": message, "finish_reason": finish}],
        "usage": usage,
    }


async def test_tool_call_extras_are_replayed_and_reasoning_counts_as_output() -> None:
    seen: list[dict[str, Any]] = []
    call = {
        "id": "call_1",
        "type": "function",
        "function": {"name": "search", "arguments": '{"q": "wheat"}'},
        "extra_content": SIGNATURE,
    }
    replies = [
        completion(
            {"role": "assistant", "content": None, "tool_calls": [call]},
            {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 40},
            "tool_calls",
        ),
        completion(
            {"role": "assistant", "content": "done"}, {"prompt_tokens": 20, "total_tokens": 27}
        ),
    ]
    p = provider(replies, seen)
    tools = [ToolSpec(name="search", description="find papers", parameters={"type": "object"})]
    first = await p.complete("sys", [Message(role="user", text="go")], tools, ModelSettings(), None)
    assert first.tool_calls[0].arguments == {"q": "wheat"}
    assert (first.usage.input_tokens, first.usage.output_tokens) == (10, 30)

    history = [
        Message(role="user", text="go"),
        first.as_message(p.name),
        Message(role="user", tool_results=[ToolResult(call_id="call_1", content="3 papers")]),
    ]
    second = await p.complete("sys", history, tools, ModelSettings(), None)
    assistant = [m for m in seen[1]["messages"] if m["role"] == "assistant"][0]
    assert assistant["tool_calls"][0]["extra_content"] == SIGNATURE
    assert assistant["tool_calls"][0]["function"] == call["function"]
    assert (second.usage.input_tokens, second.usage.output_tokens) == (20, 7)
    await p.aclose()


async def test_messages_from_other_providers_are_rebuilt_without_extras() -> None:
    seen: list[dict[str, Any]] = []
    p = provider(
        [
            completion(
                {"role": "assistant", "content": "ok"}, {"prompt_tokens": 1, "completion_tokens": 1}
            )
        ],
        seen,
    )
    foreign = Message(role="assistant", text="hi", raw=[{"type": "text"}], raw_provider="anthropic")
    await p.complete(
        "sys",
        [Message(role="user", text="a"), foreign, Message(role="user", text="b")],
        [],
        ModelSettings(),
        None,
    )
    assert seen[0]["messages"][2] == {"role": "assistant", "content": "hi"}
