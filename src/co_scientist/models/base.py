"""Shared record base, ids and agent names."""

from __future__ import annotations

import os
import time
from datetime import UTC, datetime
from enum import StrEnum
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def new_id(prefix: str) -> str:
    """Return a sortable, ULID-style id: 10 chars of time (ms) + 16 random chars."""
    ms = int(time.time() * 1000)
    rand = int.from_bytes(os.urandom(10), "big")
    chars = []
    for _ in range(10):
        chars.append(_CROCKFORD[ms & 31])
        ms >>= 5
    stamp = "".join(reversed(chars))
    rand_chars = []
    for _ in range(16):
        rand_chars.append(_CROCKFORD[rand & 31])
        rand >>= 5
    return f"{prefix}_{stamp}{''.join(rand_chars)}"


def utcnow() -> datetime:
    return datetime.now(UTC)


class AgentName(StrEnum):
    SUPERVISOR = "supervisor"
    SAFETY = "safety"
    GENERATION = "generation"
    REFLECTION = "reflection"
    RANKING = "ranking"
    PROXIMITY = "proximity"
    EVOLUTION = "evolution"
    META_REVIEW = "meta_review"


class Record(BaseModel):
    """Base for every persisted record. `KIND` names its storage collection."""

    KIND: ClassVar[str] = "record"
    ID_PREFIX: ClassVar[str] = "rec"

    model_config = ConfigDict(validate_assignment=True, extra="forbid")

    id: str = Field(default="")
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    def model_post_init(self, __context: object) -> None:
        if not self.id:
            object.__setattr__(self, "id", new_id(self.ID_PREFIX))

    def touch(self) -> None:
        self.updated_at = utcnow()

    @property
    def run_key(self) -> str | None:
        """The run this record belongs to, if any (used for indexed queries)."""
        value = getattr(self, "run_id", None)
        return value if isinstance(value, str) else None
