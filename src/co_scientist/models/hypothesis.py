"""Hypothesis and Provenance (data-model.md#hypothesis)."""

from __future__ import annotations

from enum import StrEnum
from typing import ClassVar

from pydantic import BaseModel, Field

from co_scientist.models.base import AgentName, Record


class HypothesisAuthor(StrEnum):
    AGENT = "agent"
    SCIENTIST = "scientist"


class HypothesisStatus(StrEnum):
    NEW = "new"
    REVIEWED = "reviewed"
    RANKED = "ranked"
    REJECTED = "rejected"
    WITHHELD = "withheld"


class ScientistMark(StrEnum):
    NONE = "none"
    PREFERRED = "preferred"
    REJECTED = "rejected"


class Provenance(BaseModel):
    agent: AgentName | None = None
    method: str
    parent_ids: list[str] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)
    model_profile: str | None = None
    provider: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    task_id: str | None = None
    # Where the producing call was processed (specs/002 FR-A09).
    location: str | None = None
    region_class: str | None = None


_TRANSITIONS: dict[HypothesisStatus, set[HypothesisStatus]] = {
    HypothesisStatus.NEW: {
        HypothesisStatus.REVIEWED,
        HypothesisStatus.REJECTED,
        HypothesisStatus.WITHHELD,
    },
    HypothesisStatus.REVIEWED: {
        HypothesisStatus.RANKED,
        HypothesisStatus.REJECTED,
        HypothesisStatus.WITHHELD,
    },
    HypothesisStatus.RANKED: {HypothesisStatus.REJECTED, HypothesisStatus.WITHHELD},
    HypothesisStatus.REJECTED: {HypothesisStatus.WITHHELD},
    HypothesisStatus.WITHHELD: set(),
}


class Hypothesis(Record):
    KIND: ClassVar[str] = "hypothesis"
    ID_PREFIX: ClassVar[str] = "hyp"

    run_id: str
    title: str = ""
    summary: str
    rationale: str = ""
    experiment: str = ""
    citations: list[str] = Field(default_factory=list)
    author: HypothesisAuthor = HypothesisAuthor.AGENT
    status: HypothesisStatus = HypothesisStatus.NEW
    status_reason: str | None = None
    elo: float | None = None
    matches_played: int = 0
    cluster_id: str | None = None
    scientist_mark: ScientistMark = ScientistMark.NONE
    provenance: Provenance

    def transition(self, new_status: HypothesisStatus, reason: str | None = None) -> None:
        if new_status == self.status:
            return
        if new_status not in _TRANSITIONS[self.status]:
            raise ValueError(f"invalid hypothesis transition {self.status} -> {new_status}")
        self.status = new_status
        self.status_reason = reason
        self.touch()

    def render(self) -> str:
        """Text used in prompts."""
        lines = []
        if self.title:
            lines.append(f"Title: {self.title}")
        lines.append(f"Summary: {self.summary}")
        if self.rationale:
            lines.append(f"Rationale: {self.rationale}")
        if self.experiment:
            lines.append(f"Proposed experiment: {self.experiment}")
        return "\n".join(lines)
