"""Provider-neutral client-side tool calling loop."""

from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable
from typing import Any

from co_scientist.models.model_config import ModelSettings
from co_scientist.providers.base import (
    Message,
    ModelProvider,
    ModelResponse,
    OutputRequest,
    StopKind,
    ToolResult,
    ToolSpec,
)

ToolExecutor = Callable[[dict[str, Any]], Awaitable[str]]
ResponseHook = Callable[[ModelResponse, int], None]
ErrorHook = Callable[[Exception, int], None]

MAX_TOOL_ROUNDS = 8


async def run_tool_loop(
    provider: ModelProvider,
    system: str,
    messages: list[Message],
    tools: list[ToolSpec],
    executors: dict[str, ToolExecutor],
    settings: ModelSettings,
    output: OutputRequest | None,
    on_response: ResponseHook,
    max_rounds: int = MAX_TOOL_ROUNDS,
    on_error: ErrorHook | None = None,
) -> tuple[ModelResponse, list[Message]]:
    """Call the model, run requested client tools, and repeat until it stops asking.

    Returns the final response and the full message list (input plus every turn added).
    On the last allowed round tools are withheld so the model must answer. `tools` is read on
    every round, so an executor may add tools for the rounds after it (the literature fallback
    to built-in web search does, specs/007).

    `on_error` is called with the failing call's own duration before the error propagates, so an
    audit of a failed call is not charged for the tool execution that preceded it.
    """
    history = list(messages)
    response: ModelResponse | None = None
    for round_no in range(max_rounds + 1):
        offer_tools = tools if round_no < max_rounds else []
        started = time.monotonic()
        try:
            response = await provider.complete(system, history, offer_tools, settings, output)
        except Exception as exc:
            if on_error is not None:
                on_error(exc, int((time.monotonic() - started) * 1000))
            raise
        on_response(response, int((time.monotonic() - started) * 1000))
        if response.stop != StopKind.TOOL_USE or not response.tool_calls:
            return response, history
        history.append(response.as_message(provider.name))
        results: list[ToolResult] = []
        for call in response.tool_calls:
            executor = executors.get(call.name)
            if executor is None:
                results.append(
                    ToolResult(
                        call_id=call.id, content=f"unknown tool {call.name!r}", is_error=True
                    )
                )
                continue
            try:
                content = await executor(call.arguments)
                results.append(ToolResult(call_id=call.id, content=content))
            except Exception as exc:  # tool failures go back to the model, not up the stack
                results.append(
                    ToolResult(
                        call_id=call.id,
                        content=json.dumps({"error": str(exc)}),
                        is_error=True,
                    )
                )
        history.append(Message(role="user", tool_results=results))
    assert response is not None
    return response, history
