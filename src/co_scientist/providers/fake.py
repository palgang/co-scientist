"""Replaying fake provider for offline, deterministic tests (constitution V)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from co_scientist.models.model_config import ModelProfile, ModelSettings
from co_scientist.providers.base import (
    EmbeddingResponse,
    Message,
    ModelProvider,
    ModelResponse,
    OutputRequest,
    ProviderError,
    SourceRef,
    StopKind,
    ToolCall,
    ToolSpec,
    Usage,
)


class MissingRecordingError(ProviderError):
    def __init__(self, message: str) -> None:
        super().__init__(message, retryable=False)


class RecordedResponse(BaseModel):
    text: str | None = None
    json_: Any = Field(default=None, alias="json")
    tool_calls: list[ToolCall] = Field(default_factory=list)
    sources: list[SourceRef] = Field(default_factory=list)
    stop: StopKind | None = None
    input_tokens: int = 100
    output_tokens: int = 200

    model_config = {"populate_by_name": True}

    def to_response(self, model: str) -> ModelResponse:
        text = (
            self.text
            if self.text is not None
            else json.dumps(self.json_)
            if self.json_ is not None
            else ""
        )
        stop = self.stop or (StopKind.TOOL_USE if self.tool_calls else StopKind.END)
        return ModelResponse(
            text=text,
            tool_calls=self.tool_calls,
            sources=self.sources,
            usage=Usage(input_tokens=self.input_tokens, output_tokens=self.output_tokens),
            stop=stop,
            model=model,
        )


class Recording(BaseModel):
    """Responses for calls whose system prompt (or first user message) contains `match`.

    Responses are used in order; with `cycle` the list repeats, otherwise the last one is
    reused once the list is exhausted only if `repeat_last` is set.
    """

    match: str
    responses: list[RecordedResponse]
    cycle: bool = True
    repeat_last: bool = False


Responder = Callable[[str, list[Message], list[ToolSpec]], ModelResponse | None]


class FakeModelProvider(ModelProvider):
    def __init__(
        self,
        profile: ModelProfile,
        recordings: list[Recording] | None = None,
        responder: Responder | None = None,
    ) -> None:
        super().__init__(profile)
        self.recordings = recordings or []
        self.responder = responder
        self._cursor: dict[int, int] = {}
        self.calls: list[dict[str, Any]] = []

    @classmethod
    def from_file(cls, profile: ModelProfile, path: Path) -> FakeModelProvider:
        data = json.loads(path.read_text())
        return cls(profile, [Recording.model_validate(r) for r in data])

    async def complete(
        self,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
        settings: ModelSettings,
        output: OutputRequest | None,
    ) -> ModelResponse:
        self.calls.append(
            {"system": system, "messages": messages, "tools": tools, "output": output}
        )
        if self.responder is not None:
            response = self.responder(system, messages, tools)
            if response is not None:
                return response
        haystack = system + "\n" + (messages[0].text if messages else "")
        for index, recording in enumerate(self.recordings):
            if recording.match not in haystack:
                continue
            position = self._cursor.get(index, 0)
            if position >= len(recording.responses):
                if recording.cycle:
                    position = 0
                elif recording.repeat_last:
                    position = len(recording.responses) - 1
                else:
                    continue
            self._cursor[index] = position + 1
            # A tool-calling recording only applies to the first turn of a loop.
            recorded = recording.responses[position]
            if recorded.tool_calls and messages and messages[-1].tool_results:
                continue
            return recorded.to_response(self.profile.model)
        raise MissingRecordingError(
            f"no recording matches this call (profile {self.profile.name!r}); "
            f"system starts with: {system[:120]!r}"
        )

    async def embed(self, texts: list[str]) -> EmbeddingResponse:
        return EmbeddingResponse(
            vectors=[[float(len(t)), float(sum(map(ord, t)) % 97)] for t in texts],
            usage=Usage(input_tokens=sum(len(t.split()) for t in texts)),
            model=self.profile.model,
        )
