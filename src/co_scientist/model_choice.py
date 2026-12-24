"""Which models a run may use for which agent (specs/009).

One set of rules for the web API and the CLI, so the same choice gets the same answer in both
(FR-005). Messages name profiles only, never a project, host or location, because the API shows
them to members (FR-017).
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass

from co_scientist import gemini_catalogue
from co_scientist.config import AppConfig
from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal
from co_scientist.models.model_config import (
    AgentModelAssignment,
    ModelKind,
    ModelProfile,
    ModelSettings,
    ProviderName,
    RegionPolicy,
    StructuredOutputMode,
)
from co_scientist.models.run import Budget
from co_scientist.providers.region_policy import RegionClass, classify
from co_scientist.providers.registry import plan_agents
from co_scientist.supervisor.supervisor import run_configuration

# The safety screen always uses the deployment's model (constitution, Principle III).
ASSIGNABLE = tuple(a for a in AgentName if a != AgentName.SAFETY)
SAFETY_FIXED = "the safety screen always uses the deployment's model and cannot be changed"


@dataclass(frozen=True)
class Problem:
    """Why one agent's choice is refused."""

    agent: str
    message: str
    capability: bool = False  # the model exists and is allowed, but cannot do the agent's work

    def __str__(self) -> str:
        return f"{self.agent}: {self.message}"


def is_gemini(profile: ModelProfile) -> bool:
    if profile.kind != ModelKind.CHAT:
        return False
    if profile.provider == ProviderName.GEMINI:
        return True
    return profile.is_gateway and profile.model.startswith("google/gemini-")


def eligible(config: AppConfig) -> dict[str, ModelProfile]:
    """The profiles an administrator may allow: the configured Gemini ones, then the catalogue's
    that the region policy admits."""
    configured = {name: p for name, p in config.profiles.items() if is_gemini(p)}
    return configured | _catalogue(config)


def _catalogue(config: AppConfig) -> dict[str, ModelProfile]:
    found = gemini_catalogue.profiles(config)
    return {n: p for n, p in found.items() if classify(p, config.region_policy).allowed}


def outside_policy(config: AppConfig) -> list[str]:
    """The catalogue models the region policy refuses."""
    admitted = _catalogue(config)
    return [n for n in gemini_catalogue.profiles(config) if n not in admitted]


def with_catalogue(config: AppConfig, names: Iterable[str]) -> AppConfig:
    """The configuration with those of `names` that are catalogue models added as profiles.

    Only the named ones: every profile of a run counts for its budget reserve (FR-022).
    """
    catalogue = _catalogue(config)
    added = {n: catalogue[n] for n in names if n in catalogue}
    return config.model_copy(update={"profiles": config.profiles | added}, deep=True)


def selectable(config: AppConfig, allowed: Collection[str]) -> dict[str, ModelProfile]:
    """The profiles members may choose: allowed, and still offered by the deployment."""
    return {name: p for name, p in eligible(config).items() if name in allowed}


def label(profile: ModelProfile) -> str:
    # The last segment only: a tuned model's full ID can carry its project.
    return profile.model.rsplit("/", 1)[-1]


_JSON_TEXT = {
    StructuredOutputMode.NATIVE_JSON_SCHEMA: "JSON schema output",
    StructuredOutputMode.JSON_MODE: "JSON output",
    StructuredOutputMode.NONE: "text output",
}


def describe(profile: ModelProfile, policy: RegionPolicy | None = None) -> dict[str, str | bool]:
    """What the browser may know about a model."""
    caps = profile.capabilities
    parts = [_JSON_TEXT[caps.structured_output]]
    if caps.tool_calling:
        parts.append("tools")
    if caps.builtin_web_search:
        parts.append("web search")
    parts.append(f"{caps.context_window:,}-token context")
    if profile.is_gateway and classify(profile, policy).region_class == RegionClass.NON_EU:
        parts.append("processed outside the EU")
    if note := gemini_catalogue.note(profile):
        parts.append(note)
    return {
        "name": profile.name,
        "label": label(profile),
        "capabilities": ", ".join(parts),
        "price_known": profile.pricing is not None,
    }


def defaults(config: AppConfig) -> dict[str, str]:
    """The profile each assignable agent uses when nothing is chosen for it."""
    return {a.value: config.model_for(a) for a in ASSIGNABLE}


def apply(config: AppConfig, models: Mapping[str, str]) -> AppConfig:
    """The configuration with checked choices applied; agents keep their own settings."""
    updated = with_catalogue(config, models.values())
    for name, profile in models.items():
        agent = AgentName(name)
        current = updated.agent_models.get(agent)
        updated.agent_models[agent] = AgentModelAssignment(
            agent=agent, model=profile, settings=current.settings if current else ModelSettings()
        )
    return updated


def check(
    config: AppConfig, models: Mapping[str, str], allowed: Collection[str] | None
) -> list[Problem]:
    """Every reason to refuse these choices, at most one per agent.

    `allowed` is the deployment's allow-list. None means there is no deployment (a standalone
    CLI): any profile of the configuration or the catalogue may be chosen.
    """
    problems: list[Problem] = []
    valid = {a.value for a in ASSIGNABLE}
    offered = eligible(config) | config.profiles if allowed is None else selectable(config, allowed)
    usable: dict[str, str] = {}
    for agent, profile in models.items():
        if agent == AgentName.SAFETY.value:
            problems.append(Problem(agent, SAFETY_FIXED))
        elif agent not in valid:
            names = ", ".join(a.value for a in ASSIGNABLE)
            problems.append(Problem(agent, f"unknown agent; valid: {names}"))
        elif profile not in offered:
            problems.append(
                Problem(
                    agent,
                    f"unknown model {profile!r}"
                    if allowed is None
                    else f"{profile!r} is not one of the allowed models",
                )
            )
        else:
            usable[agent] = profile
    if not usable:
        return problems
    plans = plan_agents(
        run_configuration(
            ResearchGoal(text="(model check)"), apply(config, usable), Budget(max_iterations=1)
        )
    )
    for agent, profile in usable.items():
        missing = plans[AgentName(agent)].problems
        if missing:
            reason = "; ".join(m.removeprefix(f"{agent}: ") for m in missing)
            problems.append(Problem(agent, reason, capability=True))
        elif not classify(offered[profile], config.region_policy).allowed:
            problems.append(
                Problem(
                    agent,
                    f"model {profile!r} is outside the deployment's region policy",
                    capability=True,
                )
            )
    return problems
