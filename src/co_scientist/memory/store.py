"""ContextMemory: the shared state every agent reads and the Supervisor writes."""

from __future__ import annotations

from typing import Protocol, TypeVar

from co_scientist.models.base import Record

R = TypeVar("R", bound=Record)


class NotFoundError(KeyError):
    """Raised when a record id does not exist."""


class ContextMemory(Protocol):
    def put(self, record: Record) -> None:
        """Insert or replace a record."""

    def get(self, cls: type[R], record_id: str) -> R:
        """Return the record or raise NotFoundError."""

    def find(self, cls: type[R], record_id: str) -> R | None:
        """Return the record or None."""

    def list(self, cls: type[R], run_id: str | None = None) -> list[R]:
        """Return all records of a kind, oldest first, optionally for one run."""

    def close(self) -> None:
        """Release resources."""
