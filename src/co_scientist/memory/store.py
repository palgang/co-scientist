"""ContextMemory: the shared state every agent reads and the Supervisor writes."""

from __future__ import annotations

from contextlib import AbstractContextManager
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

    def transaction(self) -> AbstractContextManager[None]:
        """Run the block as one atomic write, serialised against other processes.

        The scientist steers a run from a second process, so a check followed by a write is not
        enough on its own: the run can finish in between. Both sides wrap such a sequence in a
        transaction, which is what makes the handoff safe rather than merely narrow.
        """

    def close(self) -> None:
        """Release resources."""
