"""ModelProfile, Capabilities and per-agent assignment (data-model.md#modelprofile)."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from co_scientist.models.base import AgentName


class ProviderName(StrEnum):
    ANTHROPIC = "anthropic"
    OPENAI_COMPATIBLE = "openai_compatible"
    GEMINI = "gemini"


class ModelKind(StrEnum):
    CHAT = "chat"
    EMBEDDING = "embedding"


class SimilarityMethod(StrEnum):
    """How the Proximity agent measures how close two hypotheses are.

    `auto` is embeddings when an embedding profile is configured and TF-IDF otherwise, so a run
    never spends model calls on similarity unless it was asked to.
    """

    AUTO = "auto"
    EMBEDDINGS = "embeddings"
    MODEL_JUDGED = "model_judged"
    TF_IDF = "tf_idf"


class StructuredOutputMode(StrEnum):
    NATIVE_JSON_SCHEMA = "native_json_schema"
    JSON_MODE = "json_mode"
    NONE = "none"


class ThinkingControl(StrEnum):
    EFFORT = "effort"
    REASONING_EFFORT = "reasoning_effort"
    NONE = "none"


class Capabilities(BaseModel):
    model_config = ConfigDict(extra="forbid")

    structured_output: StructuredOutputMode = StructuredOutputMode.NONE
    tool_calling: bool = False
    builtin_web_search: bool = False
    thinking_control: ThinkingControl = ThinkingControl.NONE
    context_window: int = Field(default=32_768, ge=1)
    max_output_tokens: int = Field(default=8_192, ge=1)


class Pricing(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_per_mtok: float = Field(ge=0)
    output_per_mtok: float = Field(ge=0)
    cache_read_per_mtok: float | None = Field(default=None, ge=0)
    # Fraction added to every price, for example 0.10 for Claude on a Vertex multi-region or
    # regional endpoint, whose prices are 10% above the global endpoint's.
    endpoint_premium: float = Field(default=0.0, ge=0)

    def cost(self, input_tokens: int, output_tokens: int, cache_read_tokens: int = 0) -> float:
        cache_rate = (
            self.cache_read_per_mtok
            if self.cache_read_per_mtok is not None
            else self.input_per_mtok
        )
        base = (
            input_tokens * self.input_per_mtok
            + output_tokens * self.output_per_mtok
            + cache_read_tokens * cache_rate
        ) / 1_000_000
        return base * (1 + self.endpoint_premium)


Effort = Literal["low", "medium", "high", "xhigh", "max"]


class ModelSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effort: Effort | None = None
    max_tokens: int | None = Field(default=None, ge=1)
    temperature: float | None = Field(default=None, ge=0, le=2)

    def merged(self, override: ModelSettings | None) -> ModelSettings:
        if override is None:
            return self
        data = self.model_dump()
        data.update(override.model_dump(exclude_none=True))
        return ModelSettings(**data)


class ModelProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    provider: ProviderName
    model: str
    kind: ModelKind = ModelKind.CHAT
    platform: Literal["direct", "bedrock", "vertex"] | None = None
    region: str | None = None
    project_id: str | None = None
    base_url: str | None = None
    api_key_env: str | None = None
    capabilities: Capabilities = Field(default_factory=Capabilities)
    pricing: Pricing | None = None
    defaults: ModelSettings = Field(default_factory=ModelSettings)
    timeout_s: int = Field(default=600, ge=1)

    @field_validator("base_url")
    @classmethod
    def _base_url_has_scheme(cls, value: str | None) -> str | None:
        if value is not None and not value.startswith(("http://", "https://")):
            raise ValueError(f"base_url must start with http:// or https://, got {value!r}")
        return value

    @model_validator(mode="after")
    def _platform_rules(self) -> ModelProfile:
        if self.platform == "vertex":
            # Vertex AI is the model gateway (specs/002): Claude through the Anthropic
            # adapter, every other Vertex model through its OpenAI-compatible route.
            if self.provider not in (ProviderName.ANTHROPIC, ProviderName.OPENAI_COMPATIBLE):
                raise ValueError(
                    "platform 'vertex' is only valid for providers 'anthropic' and "
                    "'openai_compatible'"
                )
            if not self.project_id:
                raise ValueError("project_id is required for platform 'vertex'")
            if not self.region:
                raise ValueError("region is required for platform 'vertex' (a Vertex location)")
            if self.api_key_env:
                raise ValueError(
                    "api_key_env is not allowed for platform 'vertex': it authenticates with "
                    "Google Application Default Credentials"
                )
        elif self.platform not in (None, "direct") and self.provider != ProviderName.ANTHROPIC:
            raise ValueError("platform is only valid for provider 'anthropic'")
        return self

    @property
    def is_gateway(self) -> bool:
        return self.platform == "vertex"

    @property
    def publisher(self) -> str | None:
        """Who publishes the model on the gateway: `anthropic`, or the model ID's prefix."""
        if not self.is_gateway:
            return None
        if self.provider == ProviderName.ANTHROPIC:
            return "anthropic"
        return self.model.split("/", 1)[0] if "/" in self.model else None


class AgentModelAssignment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent: AgentName
    model: str
    settings: ModelSettings = Field(default_factory=ModelSettings)


class RegionAllowEntry(BaseModel):
    """An administrator's opt-in for one model at one non-EU location (specs/002 FR-A06)."""

    model_config = ConfigDict(extra="forbid")

    model: str = Field(min_length=1)
    location: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class RegionPolicy(BaseModel):
    """Where model calls may be processed (specs/002). Set only in the deployment's config."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["eu"] = "eu"
    eu_hosts: list[str] = Field(default_factory=list)
    extra_eu_locations: list[str] = Field(default_factory=list)
    allow: list[RegionAllowEntry] = Field(default_factory=list)
