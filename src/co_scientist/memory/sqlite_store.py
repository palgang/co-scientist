"""SQLite implementation of ContextMemory (research.md R5)."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from importlib import resources
from pathlib import Path
from typing import TypeVar

from co_scientist.memory.store import NotFoundError
from co_scientist.models.base import Record

SCHEMA_VERSION = 1

R = TypeVar("R", bound=Record)


class SQLiteMemory:
    """Stores every record as validated JSON, indexed by kind and run."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        # Re-entrant: a transaction holds the lock while the reads and writes inside it run.
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        # A second process writing to this workspace waits for the lock instead of failing.
        self._conn.execute("PRAGMA busy_timeout=10000")
        self._depth = 0
        self._migrate()

    def _migrate(self) -> None:
        schema = resources.files("co_scientist.memory").joinpath("schema.sql").read_text()
        with self._lock:
            self._conn.executescript(schema)
            row = self._conn.execute("SELECT version FROM schema_version").fetchone()
            if row is None:
                self._conn.execute(
                    "INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,)
                )
            elif row[0] > SCHEMA_VERSION:
                raise RuntimeError(
                    f"workspace schema v{row[0]} is newer than this version (v{SCHEMA_VERSION})"
                )

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """One atomic write, serialised against every other process on this workspace.

        `BEGIN IMMEDIATE` takes the database's write lock up front, so a check and the write
        that depends on it cannot be split by another process committing in between. Nesting is
        allowed and only the outermost block commits.
        """
        with self._lock:
            if self._depth:
                self._depth += 1
                try:
                    yield
                finally:
                    self._depth -= 1
                return
            self._conn.execute("BEGIN IMMEDIATE")
            self._depth = 1
            try:
                yield
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")
            finally:
                self._depth = 0

    def put(self, record: Record) -> None:
        record.touch()
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO records (kind, id, run_id, created_at, updated_at, data) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    record.KIND,
                    record.id,
                    record.run_key,
                    record.created_at.isoformat(),
                    record.updated_at.isoformat(),
                    record.model_dump_json(),
                ),
            )

    def find(self, cls: type[R], record_id: str) -> R | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT data FROM records WHERE kind = ? AND id = ?", (cls.KIND, record_id)
            ).fetchone()
        return cls.model_validate_json(row[0]) if row else None

    def get(self, cls: type[R], record_id: str) -> R:
        record = self.find(cls, record_id)
        if record is None:
            raise NotFoundError(f"{cls.KIND} {record_id} not found")
        return record

    def list(self, cls: type[R], run_id: str | None = None) -> list[R]:
        query = "SELECT data FROM records WHERE kind = ?"
        params: tuple[str, ...] = (cls.KIND,)
        if run_id is not None:
            query += " AND run_id = ?"
            params += (run_id,)
        query += " ORDER BY created_at, id"
        with self._lock:
            rows = self._conn.execute(query, params).fetchall()
        return [cls.model_validate_json(row[0]) for row in rows]

    def close(self) -> None:
        with self._lock:
            self._conn.close()
