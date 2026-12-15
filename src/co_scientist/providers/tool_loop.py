"""Provider-neutral client-side tool calling loop."""

from __future__ import annotations

import json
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
) -> tuple[ModelResponse, list[Message]]:
    """Call the model, run requested client tools, and repeat until it stops asking.

    Returns the final response and the full message list (input plus every turn added).
    On the last allowed round tools are withheld so the model must answer.
    """
    import time

    history = list(messages)
    response: ModelResponse | None = None
    for round_no in range(max_rounds + 1):
        offer_tools = tools if round_no < max_rounds else []
        started = time.monotonic()
        response = await provider.complete(system, history, offer_tools, settings, output)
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
