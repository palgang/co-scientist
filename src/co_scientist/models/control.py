"""RunControl: a scientist's request to a run (data-model.md#runcontrol).

A run executes in one process while the scientist steers it from another, so changes to
records the supervisor is also writing (a hypothesis's status, a pause) are handed to it as
control records instead of being written directly. The supervisor applies them in order, at
most a second later, and marks each handled. A run that is not executing applies them when it
next starts.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, ClassVar

from pydantic import Field

from co_scientist.models.base import Record


class ControlAction(StrEnum):
    PAUSE = "pause"
    MARK = "mark"
    SCIENTIST_REVIEW = "scientist_review"


class RunControl(Record):
    KIND: ClassVar[str] = "run_control"
    ID_PREFIX: ClassVar[str] = "ctl"

    run_id: str
    action: ControlAction
    payload: dict[str, Any] = Field(default_factory=dict)
    handled_at: datetime | None = None
    outcome: str | None = None
