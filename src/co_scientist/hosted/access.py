"""Who may do what (specs/003 research R6, FR-B12). Pure functions over the identity and run.

| Action                                   | Member, own run | Member, other's run | Admin |
|------------------------------------------|-----------------|---------------------|-------|
| view (list, progress, detail, export)    | yes             | yes                 | yes   |
| create a run                             | yes             | -                   | yes   |
| change (steer, pause, resume, delete)    | yes             | no                  | yes   |
| team settings                            | no              | no                  | yes   |
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from co_scientist.hosted.records import RunMeta, TeamSettings


class Role(StrEnum):
    MEMBER = "member"
    ADMIN = "admin"


class Action(StrEnum):
    VIEW = "view"
    CREATE = "create"
    CHANGE = "change"
    SETTINGS = "settings"


@dataclass(frozen=True)
class Identity:
    email: str


def role_of(identity: Identity, settings: TeamSettings) -> Role:
    return Role.ADMIN if identity.email.lower() in settings.admins else Role.MEMBER


def allowed(
    identity: Identity, action: Action, settings: TeamSettings, run: RunMeta | None = None
) -> bool:
    role = role_of(identity, settings)
    if action in (Action.VIEW, Action.CREATE):
        return True
    if action == Action.SETTINGS:
        return role == Role.ADMIN
    if run is None:
        return False
    return role == Role.ADMIN or run.owner.lower() == identity.email.lower()
