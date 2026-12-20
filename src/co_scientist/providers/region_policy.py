"""Where a model profile sends its calls, and whether the region policy allows it (specs/002).

Pure functions: no network and no credentials, so the policy is tested exhaustively offline.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import urlparse

from co_scientist.models.model_config import ModelProfile, ProviderName, RegionPolicy

# The EU multi-region: Vertex sends its requests to any region in the European Union.
EU_MULTI_REGION = "eu"

# GCP regions in EU member states (research.md R2). An explicit list, never a `europe-*` prefix:
# London (europe-west2) and Zurich (europe-west6) are in Europe but outside the EU.
EU_LOCATIONS = frozenset(
    {
        "europe-central2",  # Warsaw
        "europe-north1",  # Finland
        "europe-north2",  # Stockholm
        "europe-southwest1",  # Madrid
        "europe-west1",  # Belgium
        "europe-west3",  # Frankfurt
        "europe-west4",  # Netherlands
        "europe-west8",  # Milan
        "europe-west9",  # Paris
        "europe-west10",  # Berlin
        "europe-west12",  # Turin
    }
)

_DEFAULT_HOSTS = {
    ProviderName.ANTHROPIC: "api.anthropic.com",
    ProviderName.OPENAI_COMPATIBLE: "api.openai.com",
    ProviderName.GEMINI: "generativelanguage.googleapis.com",
}


class RegionClass(StrEnum):
    EU = "eu"
    NON_EU = "non_eu"


@dataclass(frozen=True)
class Route:
    """A profile's path to its model, as the policy sees it."""

    profile: str
    model: str
    publisher: str | None
    location: str
    region_class: RegionClass
    allowed: bool
    allow_reason: str | None = None

    @property
    def label(self) -> str:
        if self.region_class == RegionClass.EU:
            return "eu"
        if not self.allowed:
            return "refused"
        return "non-eu (allow-listed)" if self.allow_reason else "non-eu"


class RegionPolicyError(Exception):
    """A profile's route is refused by the region policy (CLI exit code 5)."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def location_of(profile: ModelProfile) -> str:
    """The Vertex location of a gateway profile, else the host its calls go to."""
    if profile.is_gateway:
        return profile.region or ""
    if profile.base_url:
        return urlparse(profile.base_url).hostname or profile.base_url
    if profile.platform == "bedrock":
        return f"bedrock:{profile.region or 'default'}"
    return _DEFAULT_HOSTS[profile.provider]


def classify(profile: ModelProfile, policy: RegionPolicy | None) -> Route:
    location = location_of(profile)
    if profile.is_gateway:
        eu_set = EU_LOCATIONS | set(policy.extra_eu_locations if policy else ())
        is_eu = location == EU_MULTI_REGION or location in eu_set
    else:
        is_eu = policy is not None and location in policy.eu_hosts
    region_class = RegionClass.EU if is_eu else RegionClass.NON_EU
    reason: str | None = None
    if policy is None or is_eu:
        allowed = True
    else:
        match = next(
            (a for a in policy.allow if a.model == profile.model and a.location == location),
            None,
        )
        allowed = match is not None
        reason = match.reason if match else None
    return Route(
        profile=profile.name,
        model=profile.model,
        publisher=profile.publisher,
        location=location,
        region_class=region_class,
        allowed=allowed,
        allow_reason=reason,
    )


@dataclass(frozen=True)
class CallRoute:
    """What a model call record says about where the call went."""

    publisher: str | None
    location: str
    region_class: RegionClass | None


def call_route(profile: ModelProfile, policy: RegionPolicy | None) -> CallRoute:
    """Gateway calls are always classified; other calls only under a policy, because without
    one an on-premises host has no known region and calling it non-EU would mislead."""
    route = classify(profile, policy)
    known = profile.is_gateway or policy is not None
    return CallRoute(
        publisher=route.publisher,
        location=route.location,
        region_class=route.region_class if known else None,
    )


def refusal(route: Route) -> str:
    return (
        f"region policy: profile {route.profile!r} routes model {route.model!r} to non-EU "
        f"location {route.location!r}; add a [[region_policy.allow]] entry to permit it"
    )


def policy_problems(profiles: Mapping[str, ModelProfile], policy: RegionPolicy | None) -> list[str]:
    """Every refused profile, used or not, so an override cannot switch one on later."""
    if policy is None:
        return []
    routes = (classify(profiles[name], policy) for name in sorted(profiles))
    return [refusal(r) for r in routes if not r.allowed]
