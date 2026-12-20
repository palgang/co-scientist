"""Access table (specs/003 T007)."""

import pytest

from co_scientist.hosted.access import Action, Identity, Role, allowed, role_of
from co_scientist.hosted.records import RunMeta, TeamSettings
from co_scientist.models.run import Budget

SETTINGS = TeamSettings(admins=["boss@lab.eu"])
RUN = RunMeta(owner="Ann@lab.eu", goal_text="g", budget=Budget(max_iterations=1))
ANN, BOB, BOSS = Identity("ann@lab.eu"), Identity("bob@lab.eu"), Identity("boss@lab.eu")


def test_roles() -> None:
    assert role_of(BOSS, SETTINGS) == Role.ADMIN
    assert role_of(ANN, SETTINGS) == Role.MEMBER


@pytest.mark.parametrize(
    ("who", "action", "run", "expected"),
    [
        (BOB, Action.VIEW, RUN, True),
        (BOB, Action.CREATE, None, True),
        (ANN, Action.CHANGE, RUN, True),  # owner, case-insensitive
        (BOB, Action.CHANGE, RUN, False),
        (BOSS, Action.CHANGE, RUN, True),
        (ANN, Action.SETTINGS, None, False),
        (BOSS, Action.SETTINGS, None, True),
        (BOSS, Action.CHANGE, None, False),
    ],
)
def test_access_table(who: Identity, action: Action, run: RunMeta | None, expected: bool) -> None:
    assert allowed(who, action, SETTINGS, run) is expected
