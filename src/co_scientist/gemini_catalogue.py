"""Gemini models offered without a configuration entry (specs/009 FR-019 to FR-022).

The models are data (`gemini_models.toml`). This module turns an entry into an ordinary Vertex
profile in the project the deployment already uses.
"""

from __future__ import annotations

import tomllib
from functools import cache
from importlib.resources import files

from pydantic import BaseModel, ConfigDict, Field

from co_scientist.config import AppConfig
from co_scientist.models.model_config import (
    Capabilities,
    ModelProfile,
    Pricing,
    ProviderName,
    StructuredOutputMode,
)
from co_scientist.providers.region_policy import classify

PREFIX = "google/"
GLOBAL = "global"
# Google's list price for the multi-regions is 10% above the global endpoint's.
MULTI_REGION_PREMIUM = 0.10


class CatalogueEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    locations: tuple[str, ...] = Field(min_length=1)
    input: float = Field(ge=0)
    output: float = Field(ge=0)
    cached: float = Field(ge=0)
    context: int = 1_048_576
    max_output: int
    note: str = ""


@cache
def entries() -> tuple[CatalogueEntry, ...]:
    text = files("co_scientist").joinpath("gemini_models.toml").read_text(encoding="utf-8")
    return tuple(CatalogueEntry.model_validate(raw) for raw in tomllib.loads(text)["models"])


def note(profile: ModelProfile) -> str:
    """What to know about a profile's model before using it, or an empty string."""
    model = profile.model.removeprefix(PREFIX)
    return next((e.note for e in entries() if e.id == model), "")


def _base(config: AppConfig) -> ModelProfile | None:
    """The configured profile whose project the catalogue's models are called in."""
    # A profile with its own endpoint is skipped: its calls are meant to go through that.
    usable = {n: p for n, p in config.profiles.items() if p.is_gateway and not p.base_url}
    if config.default_model in usable:
        return usable[config.default_model]
    gemini = (p for p in usable.values() if p.model.startswith(f"{PREFIX}gemini-"))
    return next(gemini, None) or next(iter(usable.values()), None)


def _profile(entry: CatalogueEntry, base: ModelProfile, location: str) -> ModelProfile:
    return ModelProfile(
        name=entry.id,
        provider=ProviderName.OPENAI_COMPATIBLE,
        platform="vertex",
        project_id=base.project_id,
        region=location,
        model=PREFIX + entry.id,
        capabilities=Capabilities(
            structured_output=StructuredOutputMode.JSON_MODE,
            tool_calling=True,
            context_window=entry.context,
            max_output_tokens=entry.max_output,
        ),
        pricing=Pricing(
            input_per_mtok=entry.input,
            output_per_mtok=entry.output,
            cache_read_per_mtok=entry.cached,
            endpoint_premium=0.0 if location == GLOBAL else MULTI_REGION_PREMIUM,
        ),
    )


def profiles(config: AppConfig) -> dict[str, ModelProfile]:
    """A profile for every catalogue model the configuration does not define itself.

    Each is at the first location the region policy admits, starting with the deployment's own.
    One admitted nowhere is still returned; the caller decides what to do with it.
    """
    base = _base(config)
    if base is None:
        return {}
    configured = {p.model for p in config.profiles.values() if p.is_gateway}
    found: dict[str, ModelProfile] = {}
    for entry in entries():
        if entry.id in config.profiles or PREFIX + entry.id in configured:
            continue
        locations = sorted(entry.locations, key=lambda loc: loc != base.region)
        candidates = [_profile(entry, base, loc) for loc in locations]
        found[entry.id] = next(
            (p for p in candidates if classify(p, config.region_policy).allowed), candidates[0]
        )
    return found
