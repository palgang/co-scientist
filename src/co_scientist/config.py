"""Model configuration: `co-scientist.toml` (contracts/config.md)."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from co_scientist.models.base import AgentName
from co_scientist.models.model_config import (
    AgentModelAssignment,
    Capabilities,
    ModelKind,
    ModelProfile,
    ModelSettings,
    Pricing,
    ProviderName,
    RegionPolicy,
    SimilarityMethod,
    StructuredOutputMode,
    ThinkingControl,
)
from co_scientist.models.run import LiteratureSettings

DEFAULT_CONFIG_NAME = "co-scientist.toml"
USER_CONFIG_PATH = Path.home() / ".config" / "co-scientist" / "config.toml"


class ConfigError(ValueError):
    """Invalid model configuration. The message names the file and key."""


# Adapter defaults (contracts/config.md "Rules"). Profiles override per key.
ADAPTER_CAPABILITIES: dict[ProviderName, Capabilities] = {
    ProviderName.ANTHROPIC: Capabilities(
        structured_output=StructuredOutputMode.NATIVE_JSON_SCHEMA,
        tool_calling=True,
        builtin_web_search=True,
        thinking_control=ThinkingControl.EFFORT,
        context_window=1_000_000,
        max_output_tokens=128_000,
    ),
    ProviderName.OPENAI_COMPATIBLE: Capabilities(
        structured_output=StructuredOutputMode.JSON_MODE,
        tool_calling=True,
        builtin_web_search=False,
        thinking_control=ThinkingControl.NONE,
        context_window=32_768,
        max_output_tokens=8_192,
    ),
    ProviderName.GEMINI: Capabilities(
        structured_output=StructuredOutputMode.NATIVE_JSON_SCHEMA,
        tool_calling=False,
        builtin_web_search=False,
        thinking_control=ThinkingControl.NONE,
        context_window=1_000_000,
        max_output_tokens=65_536,
    ),
}

# USD per million tokens for well-known models; anything else is "unknown" unless configured.
KNOWN_PRICING: dict[str, Pricing] = {
    "claude-opus-5-5": Pricing(input_per_mtok=4.0, output_per_mtok=20.0, cache_read_per_mtok=0.2),
    "claude-sonnet-5-5": Pricing(input_per_mtok=2.0, output_per_mtok=10.0, cache_read_per_mtok=0.1),
    "claude-haiku-5-5": Pricing(input_per_mtok=0.1, output_per_mtok=0.5),
}


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str = "<built-in defaults>"
    profiles: dict[str, ModelProfile]
    default_model: str | None
    agent_models: dict[AgentName, AgentModelAssignment] = Field(default_factory=dict)
    embedding_model: str | None = None
    similarity: SimilarityMethod = SimilarityMethod.AUTO
    literature: LiteratureSettings = Field(default_factory=LiteratureSettings)
    # Deployment-level: no CLI option or run setting can change it (specs/002 FR-A08).
    region_policy: RegionPolicy | None = None

    def model_for(self, agent: AgentName) -> str:
        assignment = self.agent_models.get(agent)
        if assignment:
            return assignment.model
        if self.default_model is None:
            raise ConfigError(f"{self.source}: agent {agent.value!r} has no model and no default")
        return self.default_model

    def settings_for(self, agent: AgentName) -> ModelSettings:
        profile = self.profiles[self.model_for(agent)]
        assignment = self.agent_models.get(agent)
        return profile.defaults.merged(assignment.settings if assignment else None)


def builtin_config() -> AppConfig:
    """Used when no config file exists: Claude Opus 5.5 for every agent."""
    return parse_config(
        {
            "models": {
                "opus": {"provider": "anthropic", "model": "claude-opus-5-5"},
            },
            "agents": {
                "default": "opus",
                "generation": {"model": "opus", "effort": "high"},
                "reflection": {"model": "opus", "effort": "high"},
            },
        },
        source="<built-in defaults>",
    )


def find_config(path: Path | None) -> Path | None:
    if path is not None:
        if not path.exists():
            raise ConfigError(f"config file not found: {path}")
        return path
    for candidate in (Path.cwd() / DEFAULT_CONFIG_NAME, USER_CONFIG_PATH):
        if candidate.exists():
            return candidate
    return None


def load_config(path: Path | None = None) -> AppConfig:
    found = find_config(path)
    if found is None:
        return builtin_config()
    try:
        data = tomllib.loads(found.read_text())
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{found}: invalid TOML: {exc}") from exc
    return parse_config(data, source=str(found))


def _profile(name: str, raw: dict[str, Any], source: str) -> ModelProfile:
    data = dict(raw)
    key = f"{source}: [models.{name}]"
    try:
        provider = ProviderName(data.get("provider", ""))
    except ValueError as exc:
        choices = ", ".join(p.value for p in ProviderName)
        raise ConfigError(f"{key}.provider must be one of {choices}") from exc
    caps = ADAPTER_CAPABILITIES[provider].model_dump()
    override = data.pop("capabilities", {}) or {}
    if not isinstance(override, dict):
        raise ConfigError(f"{key}.capabilities must be a table")
    caps.update(override)
    data["capabilities"] = caps
    model_id = data.get("model")
    if "pricing" not in data and isinstance(model_id, str) and model_id in KNOWN_PRICING:
        data["pricing"] = KNOWN_PRICING[model_id].model_dump()
    data["name"] = name
    try:
        return ModelProfile.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(f"{key}: {_first_error(exc)}") from exc


def _first_error(exc: ValidationError) -> str:
    err = exc.errors()[0]
    loc = ".".join(str(p) for p in err["loc"])
    return f"{loc}: {err['msg']}" if loc else str(err["msg"])


_SETTING_KEYS = {"effort", "max_tokens", "temperature"}


def parse_config(data: dict[str, Any], source: str) -> AppConfig:
    unknown = set(data) - {"models", "agents", "literature", "region_policy"}
    if unknown:
        raise ConfigError(f"{source}: unknown top-level key(s): {', '.join(sorted(unknown))}")
    raw_models = data.get("models", {})
    if not isinstance(raw_models, dict) or not raw_models:
        raise ConfigError(f"{source}: at least one [models.<name>] table is required")
    profiles = {name: _profile(name, raw, source) for name, raw in raw_models.items()}

    agents = dict(data.get("agents", {}))
    default = agents.pop("default", None)
    embedding = agents.pop("embedding", None)
    raw_similarity = agents.pop("similarity", SimilarityMethod.AUTO.value)
    try:
        similarity = SimilarityMethod(raw_similarity)
    except ValueError as exc:
        valid = ", ".join(m.value for m in SimilarityMethod)
        raise ConfigError(
            f"{source}: agents.similarity {raw_similarity!r} is not a method; valid: {valid}"
        ) from exc
    assignments: dict[AgentName, AgentModelAssignment] = {}
    for agent_key, raw in agents.items():
        try:
            agent = AgentName(agent_key)
        except ValueError as exc:
            valid = ", ".join(a.value for a in AgentName)
            raise ConfigError(
                f"{source}: [agents.{agent_key}] is not an agent; valid: {valid}"
            ) from exc
        if isinstance(raw, str):
            raw = {"model": raw}
        if not isinstance(raw, dict) or "model" not in raw:
            raise ConfigError(f"{source}: [agents.{agent_key}] needs a 'model' key")
        extra = set(raw) - {"model"} - _SETTING_KEYS
        if extra:
            raise ConfigError(
                f"{source}: [agents.{agent_key}] unknown key(s): {', '.join(sorted(extra))}"
            )
        settings_data = {k: v for k, v in raw.items() if k in _SETTING_KEYS}
        try:
            settings = ModelSettings(**settings_data)
        except ValidationError as exc:
            raise ConfigError(f"{source}: [agents.{agent_key}] {_first_error(exc)}") from exc
        assignments[agent] = AgentModelAssignment(
            agent=agent, model=raw["model"], settings=settings
        )

    try:
        literature = LiteratureSettings.model_validate(data.get("literature", {}))
    except ValidationError as exc:
        raise ConfigError(f"{source}: [literature] {_first_error(exc)}") from exc

    region_policy: RegionPolicy | None = None
    if "region_policy" in data:
        try:
            region_policy = RegionPolicy.model_validate(data["region_policy"])
        except ValidationError as exc:
            raise ConfigError(f"{source}: [region_policy] {_first_error(exc)}") from exc

    config = AppConfig(
        source=source,
        profiles=profiles,
        default_model=default,
        agent_models=assignments,
        embedding_model=embedding,
        similarity=similarity,
        literature=literature,
        region_policy=region_policy,
    )
    validate_config(config)
    return config


def validate_config(config: AppConfig) -> None:
    src = config.source
    names = set(config.profiles)
    if config.region_policy is not None:
        for name, profile in config.profiles.items():
            if profile.is_gateway and profile.base_url:
                # The host is derived from the declared location, so a hand-written URL
                # cannot send calls somewhere other than what the policy classified.
                raise ConfigError(
                    f"{src}: [models.{name}] base_url is not allowed for a gateway profile "
                    "under [region_policy]; the endpoint follows from 'region'"
                )
    if config.default_model is not None and config.default_model not in names:
        raise ConfigError(f"{src}: agents.default refers to unknown model {config.default_model!r}")
    for agent, assignment in config.agent_models.items():
        if assignment.model not in names:
            raise ConfigError(
                f"{src}: [agents.{agent.value}] refers to unknown model {assignment.model!r}"
            )
    for agent in AgentName:
        name = config.model_for(agent)
        if config.profiles[name].kind != ModelKind.CHAT:
            raise ConfigError(
                f"{src}: agent {agent.value!r} is assigned embedding model {name!r}; "
                "agents need a chat model"
            )
    if config.embedding_model is not None:
        if config.embedding_model not in names:
            raise ConfigError(
                f"{src}: agents.embedding refers to unknown model {config.embedding_model!r}"
            )
        if config.profiles[config.embedding_model].kind != ModelKind.EMBEDDING:
            raise ConfigError(
                f'{src}: agents.embedding must name a profile with kind = "embedding"'
            )
    if config.similarity == SimilarityMethod.EMBEDDINGS and config.embedding_model is None:
        raise ConfigError(
            f'{src}: agents.similarity = "embeddings" needs agents.embedding to name an '
            "embedding profile"
        )


def apply_overrides(
    config: AppConfig, model_overrides: list[str] | None = None, default_model: str | None = None
) -> AppConfig:
    """CLI `--model AGENT=PROFILE` and `--default-model PROFILE` for a single run."""
    updated = config.model_copy(deep=True)
    if default_model is not None:
        # The safety screen keeps the configured model whatever a run asks for (specs/009 FR-012).
        updated.agent_models.setdefault(
            AgentName.SAFETY,
            AgentModelAssignment(agent=AgentName.SAFETY, model=config.model_for(AgentName.SAFETY)),
        )
        updated.default_model = default_model
    for item in model_overrides or []:
        if "=" not in item:
            raise ConfigError(f"--model expects AGENT=PROFILE, got {item!r}")
        agent_key, profile = (part.strip() for part in item.split("=", 1))
        try:
            agent = AgentName(agent_key)
        except ValueError as exc:
            raise ConfigError(f"--model: unknown agent {agent_key!r}") from exc
        if agent == AgentName.SAFETY:
            raise ConfigError(
                "--model: safety: the safety screen always uses the deployment's model and "
                "cannot be changed"
            )
        current = updated.agent_models.get(agent)
        settings = current.settings if current else ModelSettings()
        updated.agent_models[agent] = AgentModelAssignment(
            agent=agent, model=profile, settings=settings
        )
    updated.source = f"{config.source} (with command-line overrides)"
    validate_config(updated)
    return updated
