"""TournamentMatch, Cluster and MetaReview (data-model.md)."""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum
from typing import ClassVar

from pydantic import BaseModel, Field, model_validator

from co_scientist.models.base import Record
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus


class MatchFormat(StrEnum):
    SINGLE_TURN = "single_turn"
    DEBATE = "debate"


class TournamentMatch(Record):
    KIND: ClassVar[str] = "match"
    ID_PREFIX: ClassVar[str] = "match"

    run_id: str
    a_id: str
    b_id: str
    format: MatchFormat
    transcript: str = ""
    winner_id: str | None = None
    elo_before: tuple[float, float]
    elo_after: tuple[float, float]
    model: str | None = None
    # The run iteration the match was played in; None on records from older runs.
    iteration: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _check(self) -> TournamentMatch:
        if self.a_id == self.b_id:
            raise ValueError("a match needs two distinct hypotheses")
        if self.winner_id is not None and self.winner_id not in (self.a_id, self.b_id):
            raise ValueError("winner must be one of the two hypotheses")
        if self.winner_id is None and self.elo_after != self.elo_before:
            raise ValueError("a void match must not change ratings")
        return self


class Cluster(Record):
    KIND: ClassVar[str] = "cluster"
    ID_PREFIX: ClassVar[str] = "clu"

    run_id: str
    member_ids: list[str] = Field(default_factory=list)
    label: str = ""
    duplicate_pairs: list[tuple[str, str]] = Field(default_factory=list)


def current_clusters(
    clusters: Iterable[Cluster], hypotheses: Iterable[Hypothesis]
) -> list[Cluster]:
    """The clusters from the latest Proximity pass: those a ranked hypothesis points at.

    Each pass re-clusters the whole ranked pool and moves every member to a new cluster, so a
    cluster no ranked hypothesis references belongs to a superseded clustering.
    """
    referenced = {
        h.cluster_id
        for h in hypotheses
        if h.status == HypothesisStatus.RANKED and h.cluster_id is not None
    }
    return [c for c in clusters if c.id in referenced]


class ResearchDirection(BaseModel):
    title: str
    summary: str
    hypothesis_ids: list[str] = Field(default_factory=list)
    next_experiments: list[str] = Field(default_factory=list)


class MetaReview(Record):
    KIND: ClassVar[str] = "meta_review"
    ID_PREFIX: ClassVar[str] = "meta"

    run_id: str
    iteration: int = Field(ge=0)
    kind: str  # "feedback" or "overview"
    content: str
    directions: list[ResearchDirection] = Field(default_factory=list)
