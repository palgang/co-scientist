"""ResearchGoal (data-model.md#researchgoal)."""

from __future__ import annotations

from enum import StrEnum
from typing import ClassVar

from pydantic import BaseModel, Field, field_validator

from co_scientist.models.base import Record


class SafetyVerdict(StrEnum):
    PENDING = "pending"
    ALLOWED = "allowed"
    REFUSED = "refused"


class Attachment(BaseModel):
    name: str
    content: str


class ResearchGoal(Record):
    KIND: ClassVar[str] = "goal"
    ID_PREFIX: ClassVar[str] = "goal"

    text: str
    constraints: list[str] = Field(default_factory=list)
    preferences: list[str] = Field(default_factory=list)
    seed_hypotheses: list[str] = Field(default_factory=list)
    attachments: list[Attachment] = Field(default_factory=list)
    safety_verdict: SafetyVerdict = SafetyVerdict.PENDING
    safety_reason: str | None = None

    @field_validator("text")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("research goal text must not be empty")
        return value.strip()

    def describe(self) -> str:
        """Render the goal, constraints and preferences for prompts."""
        parts = [f"Research goal: {self.text}"]
        if self.constraints:
            parts.append("Constraints:\n" + "\n".join(f"- {c}" for c in self.constraints))
        if self.preferences:
            parts.append("Preferences:\n" + "\n".join(f"- {p}" for p in self.preferences))
        for attachment in self.attachments:
            parts.append(f"Reference document '{attachment.name}':\n{attachment.content}")
        return "\n\n".join(parts)
