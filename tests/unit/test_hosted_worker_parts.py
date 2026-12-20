"""Leases and snapshots (specs/003 T010)."""

from __future__ import annotations

import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest

from co_scientist.hosted.snapshot import (
    LeaseHeld,
    LeaseKeeper,
    LeaseLost,
    SnapshotCache,
    SnapshotWriter,
    download,
    snapshot_bytes,
)
from co_scientist.hosted.store import LocalBlobStore, PreconditionFailed
from co_scientist.hosted.team import lease_key


@pytest.fixture
def store(tmp_path: Path) -> LocalBlobStore:
    return LocalBlobStore(tmp_path / "bucket")


def test_lease_is_taken_renewed_and_released(store: LocalBlobStore) -> None:
    lease = LeaseKeeper(store, "hr_1", "exec-a")
    lease.acquire()
    first = lease.generation
    lease.renew()
    assert lease.generation != first
    lease.release()
    assert store.get(lease_key("hr_1")) is None


def test_a_held_lease_is_refused_to_another_holder(store: LocalBlobStore) -> None:
    LeaseKeeper(store, "hr_1", "exec-a").acquire()
    with pytest.raises(LeaseHeld):
        LeaseKeeper(store, "hr_1", "exec-b").acquire()


def test_the_same_holder_may_take_its_lease_again(store: LocalBlobStore) -> None:
    LeaseKeeper(store, "hr_1", "exec-a").acquire()
    LeaseKeeper(store, "hr_1", "exec-a").acquire()


def test_an_expired_lease_is_taken_over_and_the_old_holder_loses_it(store: LocalBlobStore) -> None:
    old = LeaseKeeper(store, "hr_1", "exec-a", ttl=timedelta(seconds=-1))
    old.acquire()
    new = LeaseKeeper(store, "hr_1", "exec-b")
    new.acquire()
    with pytest.raises(LeaseLost):
        old.renew()
    old.release()  # releasing a lost lease leaves the new holder's lease alone
    assert store.get(lease_key("hr_1")) is not None


def make_db(path: Path, rows: int) -> None:
    con = sqlite3.connect(str(path))
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE IF NOT EXISTS t (n INTEGER)")
    con.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(rows)])
    con.commit()
    con.close()


def count(path: Path) -> int:
    con = sqlite3.connect(str(path))
    try:
        return int(con.execute("SELECT count(*) FROM t").fetchone()[0])
    finally:
        con.close()


def test_snapshot_is_a_consistent_copy_of_a_wal_database(tmp_path: Path) -> None:
    db = tmp_path / "live.db"
    make_db(db, 5)
    copy = tmp_path / "copy.db"
    copy.write_bytes(snapshot_bytes(db))
    assert count(copy) == 5


def test_a_stale_writer_cannot_overwrite_a_newer_snapshot(
    store: LocalBlobStore, tmp_path: Path
) -> None:
    db = tmp_path / "live.db"
    make_db(db, 1)
    first = SnapshotWriter(store, "hr_1", None)
    first.upload(db)
    second = SnapshotWriter(store, "hr_1", download(store, "hr_1", tmp_path / "b.db"))
    second.upload(db)
    with pytest.raises(PreconditionFailed):
        first.upload(db)


def test_the_read_cache_refreshes_only_when_the_snapshot_changed(
    store: LocalBlobStore, tmp_path: Path
) -> None:
    db = tmp_path / "live.db"
    make_db(db, 2)
    writer = SnapshotWriter(store, "hr_1", None)
    writer.upload(db)
    cache = SnapshotCache(store, tmp_path / "read")
    assert cache.memory("hr_x") is None
    one = cache.memory("hr_1")
    assert one is cache.memory("hr_1")
    make_db(db, 3)
    writer.upload(db)
    assert cache.memory("hr_1") is not one
    cache.close()
