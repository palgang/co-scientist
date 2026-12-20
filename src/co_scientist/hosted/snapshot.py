"""Run workspaces as snapshots in the bucket (specs/003 research R3, R4).

The worker holding a run's lease is the only writer of its workspace. It uploads consistent
copies with a generation precondition, so a worker that lost its lease can never overwrite what
its successor wrote. Readers (the API) download the latest snapshot, cached by generation.
"""

from __future__ import annotations

import contextlib
import sqlite3
import tempfile
import threading
from datetime import timedelta
from pathlib import Path

from co_scientist.hosted.records import Lease
from co_scientist.hosted.store import BlobStore, PreconditionFailed
from co_scientist.hosted.team import lease_key, workspace_key
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import utcnow


def snapshot_bytes(db_path: Path) -> bytes:
    """A consistent copy of a live SQLite database (the backup API, not a file copy)."""
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "snapshot.db"
        source = sqlite3.connect(str(db_path))
        dest = sqlite3.connect(str(target))
        try:
            source.backup(dest)
        finally:
            dest.close()
            source.close()
        return target.read_bytes()


class SnapshotWriter:
    def __init__(self, store: BlobStore, run_id: str, generation: int | None) -> None:
        self.store = store
        self.key = workspace_key(run_id)
        self.generation = generation

    def upload(self, db_path: Path) -> None:
        """Raises PreconditionFailed if anyone else wrote the snapshot since we read it."""
        data = snapshot_bytes(db_path)
        self.generation = self.store.put(
            self.key, data, self.generation if self.generation is not None else 0
        )


def download(store: BlobStore, run_id: str, dest: Path) -> int | None:
    blob = store.get(workspace_key(run_id))
    if blob is None:
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("-wal", "-shm"):
        Path(str(dest) + suffix).unlink(missing_ok=True)
    dest.write_bytes(blob.data)
    return blob.generation


class SnapshotCache:
    """The API's read-only view of runs: one local copy per run, refreshed when it changed."""

    def __init__(self, store: BlobStore, directory: Path) -> None:
        self.store = store
        self.directory = directory
        self._lock = threading.Lock()
        self._open: dict[str, tuple[int, SQLiteMemory]] = {}

    def memory(self, run_id: str) -> SQLiteMemory | None:
        with self._lock:
            blob = self.store.get(workspace_key(run_id))
            if blob is None:
                return None
            cached = self._open.get(run_id)
            if cached and cached[0] == blob.generation:
                return cached[1]
            if cached:
                cached[1].close()
            path = self.directory / run_id / f"{blob.generation}.db"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(blob.data)
            memory = SQLiteMemory(path)
            self._open[run_id] = (blob.generation, memory)
            return memory

    def close(self) -> None:
        with self._lock:
            for _, memory in self._open.values():
                memory.close()
            self._open.clear()


class LeaseHeld(Exception):
    """Another worker execution is working on this run."""


class LeaseLost(Exception):
    """Our lease was taken over: stop writing."""


class LeaseKeeper:
    def __init__(
        self,
        store: BlobStore,
        run_id: str,
        holder: str,
        ttl: timedelta = timedelta(seconds=60),
    ) -> None:
        self.store = store
        self.key = lease_key(run_id)
        self.holder = holder
        self.ttl = ttl
        self.generation: int | None = None

    def _write(self, required: int) -> None:
        lease = Lease(holder=self.holder, expires_at=utcnow() + self.ttl)
        self.generation = self.store.put(self.key, lease.model_dump_json().encode(), required)

    def acquire(self) -> None:
        blob = self.store.get(self.key)
        if blob is not None:
            current = Lease.model_validate_json(blob.data)
            if current.holder != self.holder and current.expires_at > utcnow():
                raise LeaseHeld(f"held by {current.holder} until {current.expires_at}")
        try:
            self._write(blob.generation if blob is not None else 0)
        except PreconditionFailed as exc:
            raise LeaseHeld("taken by another worker") from exc

    def renew(self) -> None:
        if self.generation is None:
            raise LeaseLost("not held")
        try:
            self._write(self.generation)
        except PreconditionFailed as exc:
            self.generation = None
            raise LeaseLost("taken over by another worker") from exc

    def release(self) -> None:
        if self.generation is None:
            return
        with contextlib.suppress(PreconditionFailed):
            self.store.delete(self.key, self.generation)
        self.generation = None
