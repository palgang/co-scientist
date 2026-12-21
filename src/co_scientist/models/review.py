"""Review (data-model.md#review)."""

from __future__ import annotations

from enum import StrEnum
from typing import ClassVar

from pydantic import Field, field_validator

from co_scientist.models.base import Record

CRITERIA = ("correctness", "novelty", "quality", "testability", "safety")


class Reviewer(StrEnum):
    REFLECTION = "reflection"
    SCIENTIST = "scientist"


class ReviewKind(StrEnum):
    INITIAL = "initial"
    FULL = "full"
    DEEP_VERIFICATION = "deep_verification"
    OBSERVATION = "observation"
    SIMULATION = "simulation"
    TOURNAMENT = "tournament"
    SCIENTIST = "scientist"


class ReviewVerdict(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    UNSAFE = "unsafe"


class EvidenceStrength(StrEnum):
    """How strong the literature evidence is, judged by a grounded review (specs/007 FR-015)."""

    STRONG = "strong"
    MODERATE = "moderate"
    WEAK = "weak"
    NONE = "none"


class Review(Record):
    KIND: ClassVar[str] = "review"
    ID_PREFIX: ClassVar[str] = "rev"

    run_id: str
    hypothesis_id: str
    reviewer: Reviewer
    kind: ReviewKind
    scores: dict[str, int] = Field(default_factory=dict)
    verdict: ReviewVerdict
    critique: str = ""
    source_ids: list[str] = Field(default_factory=list)
    model: str | None = None
    # The run iteration the review was recorded in; None on records from older runs.
    iteration: int | None = Field(default=None, ge=0)
    # Full and deep reviews only; None for other kinds and older records (specs/007).
    evidence_strength: EvidenceStrength | None = None

    @field_validator("scores")
    @classmethod
    def _scores_in_range(cls, value: dict[str, int]) -> dict[str, int]:
        for criterion, score in value.items():
            if criterion not in CRITERIA:
                raise ValueError(f"unknown review criterion {criterion!r}")
            if not 1 <= score <= 5:
                raise ValueError(f"score for {criterion} must be 1-5, got {score}")
        return value

    @property
    def mean_score(self) -> float | None:
        return sum(self.scores.values()) / len(self.scores) if self.scores else None
