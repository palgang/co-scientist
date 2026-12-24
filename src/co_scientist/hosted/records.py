"""Hosted records stored as JSON objects in the deployment's bucket (specs/003 data-model.md)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

from co_scientist.models.base import new_id, utcnow
from co_scientist.models.run import Budget, BudgetRaise

SCHEMA_VERSION = 1


class HostedRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    schema_version: int = SCHEMA_VERSION

    @field_validator("schema_version")
    @classmethod
    def _not_newer(cls, value: int) -> int:
        if value > SCHEMA_VERSION:
            raise ValueError(
                f"record schema v{value} is newer than this version (v{SCHEMA_VERSION})"
            )
        return value


def default_budget() -> Budget:
    return Budget(max_cost_usd=5.0, max_wall_clock_s=8 * 3600, max_iterations=3)


class TeamSettings(HostedRecord):
    admins: list[str] = Field(default_factory=list)
    default_budget: Budget = Field(default_factory=default_budget)
    monthly_cap_usd: float = Field(default=20.0, gt=0)
    max_concurrent_runs: int = Field(default=3, ge=1)
    segment_seconds: int = Field(default=4 * 3600, ge=60)
    max_consecutive_failures: int = Field(default=3, ge=1)
    # Profile names of the Gemini models members may choose for a run (specs/009 FR-009).
    allowed_models: list[str] = Field(default_factory=list)

    @field_validator("allowed_models")
    @classmethod
    def _unique_names(cls, value: list[str]) -> list[str]:
        return sorted(set(value))


class AuditEntry(HostedRecord):
    id: str = Field(default_factory=lambda: new_id("aud"))
    at: datetime = Field(default_factory=utcnow)
    actor: str
    action: str
    target: str = ""
    changes: dict[str, Any] = Field(default_factory=dict)


class HostedState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    BETWEEN_SEGMENTS = "between_segments"
    PAUSED = "paused"
    STOPPED = "stopped"
    COMPLETED = "completed"
    REFUSED = "refused"
    FAILED = "failed"
    DELETED = "deleted"


ACTIVE = {HostedState.QUEUED, HostedState.RUNNING, HostedState.BETWEEN_SEGMENTS}
FINAL = {HostedState.COMPLETED, HostedState.REFUSED, HostedState.FAILED, HostedState.DELETED}


class RunModels(BaseModel):
    """The models a run was submitted with (specs/009 data-model.md). Written once."""

    model_config = ConfigDict(extra="ignore")

    chosen: dict[str, str] = Field(default_factory=dict)
    default_model: str | None = None
    defaults: dict[str, str] = Field(default_factory=dict)


class RunMeta(HostedRecord):
    id: str = Field(default_factory=lambda: new_id("hr"))
    owner: str
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    goal_text: str
    constraints: list[str] = Field(default_factory=list)
    preferences: list[str] = Field(default_factory=list)
    seed_hypotheses: list[str] = Field(default_factory=list)
    budget: Budget
    budget_source: Literal["member", "default"] = "default"
    budget_raises: list[BudgetRaise] = Field(default_factory=list)  # oldest first (specs/010)
    # None for a run stored before specs/009: it uses the deployment's configuration.
    models: RunModels | None = None
    state: HostedState = HostedState.QUEUED
    run_id: str | None = None
    status_message: str = "queued"
    segments: int = 0
    consecutive_failures: int = 0
    spend_usd: float = 0.0
    unpriced_calls: int = 0
    tokens: int = 0

    @computed_field  # type: ignore[prop-decorator]
    @property
    def title(self) -> str:
        first = self.goal_text.strip().splitlines()[0] if self.goal_text.strip() else ""
        return first[:120]


class Lease(HostedRecord):
    holder: str
    expires_at: datetime


SteeringAction = Literal["add_hypothesis", "add_review", "mark", "pause"]


class SteeringRequest(HostedRecord):
    id: str = Field(default_factory=lambda: new_id("str"))
    run_id: str
    actor: str
    at: datetime = Field(default_factory=utcnow)
    action: SteeringAction
    payload: dict[str, Any] = Field(default_factory=dict)


class MonthSpend(HostedRecord):
    month: str
    cost_usd: float = 0.0
    unpriced_calls: int = 0
    tokens: int = 0

    def add(self, other: MonthSpend) -> None:
        self.cost_usd += other.cost_usd
        self.unpriced_calls += other.unpriced_calls
        self.tokens += other.tokens


def month_of(at: datetime) -> str:
    return at.strftime("%Y-%m")
