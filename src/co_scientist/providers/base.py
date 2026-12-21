"""Provider-neutral interfaces (contracts/agents.md: ModelProvider, LiteratureSource)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from enum import StrEnum
from typing import Any, Literal, Protocol
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field

from co_scientist.models.model_config import Capabilities, ModelProfile, ModelSettings
from co_scientist.models.telemetry import DoiCheck, SourceKind


class StopKind(StrEnum):
    END = "end"
    MAX_TOKENS = "max_tokens"
    TOOL_USE = "tool_use"
    REFUSAL = "refusal"
    ERROR = "error"


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolResult(BaseModel):
    call_id: str
    content: str
    is_error: bool = False


class Message(BaseModel):
    """One conversation turn. `raw` keeps the provider's own content for exact replay."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    role: Literal["user", "assistant"]
    text: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_results: list[ToolResult] = Field(default_factory=list)
    raw: Any = Field(default=None, exclude=True)
    raw_provider: str | None = Field(default=None, exclude=True)


class ToolSpec(BaseModel):
    name: str
    description: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    builtin: Literal["web_search", "web_fetch"] | None = None


class SourceRef(BaseModel):
    """A literature hit or a page the model read."""

    url: str
    title: str = ""
    excerpt: str = ""
    # specs/007: None means "classify from the URL" (literature/credibility.py).
    kind: SourceKind | None = None
    retracted: bool = False
    doi: str | None = None
    # The service that returned it, e.g. "OpenAlex"; empty for provider web search.
    retrieved_from: str = ""


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens + self.cache_read_tokens

    def add(self, other: Usage) -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cache_read_tokens += other.cache_read_tokens


class OutputRequest(BaseModel):
    """How the caller wants JSON back. `mode` is native_json_schema or json_mode."""

    name: str
    json_schema: dict[str, Any]
    mode: Literal["native_json_schema", "json_mode"]

    model_config = ConfigDict(populate_by_name=True)


class ModelResponse(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    text: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    sources: list[SourceRef] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    stop: StopKind = StopKind.END
    stop_detail: str | None = None
    model: str = ""
    dropped_settings: list[str] = Field(default_factory=list)
    # False when the endpoint returned no token usage: the call is then charged a
    # conservative estimate (the prompt size and the output ceiling).
    usage_reported: bool = True
    raw: Any = Field(default=None, exclude=True)

    def as_message(self, provider: str) -> Message:
        return Message(
            role="assistant",
            text=self.text,
            tool_calls=self.tool_calls,
            raw=self.raw,
            raw_provider=provider,
        )


class EmbeddingResponse(BaseModel):
    vectors: list[list[float]] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    model: str = ""


class ProviderError(Exception):
    def __init__(self, message: str, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


class RefusalError(ProviderError):
    """The model declined. Never retried around (constitution III)."""

    def __init__(self, message: str) -> None:
        super().__init__(message, retryable=False)


class ModelProvider(ABC):
    """One adapter instance per model profile."""

    def __init__(self, profile: ModelProfile) -> None:
        self.profile = profile

    @property
    def capabilities(self) -> Capabilities:
        return self.profile.capabilities

    @property
    def name(self) -> str:
        return self.profile.provider.value

    @property
    def endpoint_host(self) -> str | None:
        if self.profile.base_url:
            return urlparse(self.profile.base_url).hostname
        return None

    @abstractmethod
    async def complete(
        self,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
        settings: ModelSettings,
        output: OutputRequest | None,
    ) -> ModelResponse:
        """One model turn (a provider may loop internally over server-tool pauses)."""

    async def embed(self, texts: list[str]) -> EmbeddingResponse:
        """Embed texts in order, reporting the usage the endpoint returned."""
        raise ProviderError(f"profile {self.profile.name!r} does not support embeddings", False)

    async def aclose(self) -> None:  # noqa: B027 - optional hook
        """Release clients."""


class LiteratureSource(Protocol):
    name: str

    async def search(self, query: str, limit: int) -> list[SourceRef]: ...

    async def fetch(self, ref: str) -> SourceRef: ...


class DoiResult(BaseModel):
    """A DOI check: its outcome, the registered work type when known, and why it failed."""

    check: DoiCheck
    kind: SourceKind | None = None
    error: str | None = None


class CitationVerifier(Protocol):
    """Checks a cited source's DOI against a registry (specs/007 FR-010)."""

    async def check(self, doi: str, title: str) -> DoiResult: ...
