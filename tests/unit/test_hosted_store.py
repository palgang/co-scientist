"""BlobStore contract, for the local store and the Cloud Storage client (specs/003 T003)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from co_scientist.hosted.store import BlobStore, GcsBlobStore, LocalBlobStore, PreconditionFailed
from tests.fixtures.stub_gcs import stub_gcs


@pytest.fixture(params=["local", "gcs"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[BlobStore]:
    if request.param == "local":
        yield LocalBlobStore(tmp_path / "bucket")
        return
    with stub_gcs() as stub:
        yield GcsBlobStore("bkt", token=lambda: "tok", endpoint=stub.url)


def test_put_get_overwrite(store: BlobStore) -> None:
    assert store.get("runs/a/meta.json") is None
    g1 = store.put("runs/a/meta.json", b"one")
    blob = store.get("runs/a/meta.json")
    assert blob is not None and blob.data == b"one" and blob.generation == g1
    g2 = store.put("runs/a/meta.json", b"two")
    assert g2 != g1
    assert store.get("runs/a/meta.json").data == b"two"  # type: ignore[union-attr]


def test_conditional_writes(store: BlobStore) -> None:
    g = store.put("k", b"x", if_generation_match=0)
    with pytest.raises(PreconditionFailed):
        store.put("k", b"y", if_generation_match=0)  # must not exist
    with pytest.raises(PreconditionFailed):
        store.put("k", b"y", if_generation_match=g + 12345)
    store.put("k", b"y", if_generation_match=g)
    assert store.get("k").data == b"y"  # type: ignore[union-attr]


def test_list_with_paging_and_delete(store: BlobStore) -> None:
    for name in ["runs/a/inbox/1.json", "runs/a/inbox/2.json", "runs/a/inbox/3.json", "runs/b/x"]:
        store.put(name, b"{}")
    assert store.list("runs/a/inbox/") == [
        "runs/a/inbox/1.json",
        "runs/a/inbox/2.json",
        "runs/a/inbox/3.json",
    ]
    assert store.delete("runs/a/inbox/2.json") is True
    assert store.delete("runs/a/inbox/2.json") is False
    assert store.list("runs/a/") == ["runs/a/inbox/1.json", "runs/a/inbox/3.json"]


def test_names_with_unusual_characters(store: BlobStore) -> None:
    store.put("runs/x y/spend/2026-12.json", b"1")
    assert store.get("runs/x y/spend/2026-12.json") is not None


def test_local_store_refuses_escaping_paths(tmp_path: Path) -> None:
    store = LocalBlobStore(tmp_path / "bucket")
    with pytest.raises(ValueError):
        store.put("../outside", b"x")


def test_gcs_sends_bearer_token() -> None:
    with stub_gcs() as stub:
        GcsBlobStore("bkt", token=lambda: "tok-1", endpoint=stub.url).put("k", b"x")
        assert stub.auth_headers == ["Bearer tok-1"]
