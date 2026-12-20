"""Object storage for the hosted deployment (specs/003 research R3, R4).

`BlobStore` is the small part of Cloud Storage the deployment relies on: whole-object reads and
writes, listing by prefix, and generation preconditions, which give the leases and the snapshot
updates their compare-and-set. `LocalBlobStore` keeps the same semantics in a directory, for tests
and for running the API and workers on one machine.
"""

from __future__ import annotations

import fcntl
import json
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

import httpx

GCS_ENDPOINT = "https://storage.googleapis.com"


class PreconditionFailed(Exception):
    """The object's generation was not the one the write required."""


@dataclass(frozen=True)
class Blob:
    data: bytes
    generation: int


class BlobStore(Protocol):
    #: True for a store on this machine: only then is a development identity accepted.
    local: bool

    def get(self, key: str) -> Blob | None: ...

    def put(self, key: str, data: bytes, if_generation_match: int | None = None) -> int:
        """Write and return the new generation. `if_generation_match=0`: must not exist."""
        ...

    def delete(self, key: str, if_generation_match: int | None = None) -> bool: ...

    def list(self, prefix: str) -> list[str]: ...


class LocalBlobStore:
    """A bucket in a directory. Safe across processes on one machine (an exclusive file lock)."""

    local = True

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._meta = self.root / ".generations.json"

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root) or path == self.root or key.startswith("."):
            raise ValueError(f"invalid object name {key!r}")
        return path

    @contextmanager
    def _locked(self) -> Iterator[dict[str, int]]:
        with open(self.root / ".lock", "a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                gens: dict[str, int] = (
                    json.loads(self._meta.read_text()) if self._meta.exists() else {}
                )
                yield gens
                tmp = self._meta.with_suffix(".tmp")
                tmp.write_text(json.dumps(gens))
                os.replace(tmp, self._meta)
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def get(self, key: str) -> Blob | None:
        path = self._path(key)
        with self._locked() as gens:
            if key not in gens or not path.exists():
                return None
            return Blob(path.read_bytes(), gens[key])

    def put(self, key: str, data: bytes, if_generation_match: int | None = None) -> int:
        path = self._path(key)
        with self._locked() as gens:
            _check(gens.get(key), if_generation_match)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, path)
            generation = max(gens.values(), default=1000) + 1
            gens[key] = generation
            return generation

    def delete(self, key: str, if_generation_match: int | None = None) -> bool:
        path = self._path(key)
        with self._locked() as gens:
            if key not in gens:
                return False
            _check(gens[key], if_generation_match)
            path.unlink(missing_ok=True)
            del gens[key]
            return True

    def list(self, prefix: str) -> list[str]:
        with self._locked() as gens:
            return sorted(k for k in gens if k.startswith(prefix))


def _check(current: int | None, required: int | None) -> None:
    if required is None:
        return
    if required == 0 and current is None:
        return
    if current != required:
        raise PreconditionFailed(f"generation is {current}, write required {required}")


class GcsBlobStore:
    """Cloud Storage through its JSON API, authenticated with the service identity's token."""

    local = False

    def __init__(
        self,
        bucket: str,
        token: Callable[[], str],
        endpoint: str = GCS_ENDPOINT,
        timeout: float = 30.0,
    ) -> None:
        self.bucket = bucket
        self._token = token
        self._endpoint = endpoint.rstrip("/")
        self._client = httpx.Client(timeout=timeout)

    def _headers(self) -> dict[str, str]:
        return {"authorization": f"Bearer {self._token()}"}

    def _object_url(self, key: str) -> str:
        return f"{self._endpoint}/storage/v1/b/{self.bucket}/o/{quote(key, safe='')}"

    @staticmethod
    def _raise(response: httpx.Response) -> None:
        if response.status_code == 412:
            raise PreconditionFailed(response.text[:200])
        response.raise_for_status()

    def get(self, key: str) -> Blob | None:
        response = self._client.get(
            self._object_url(key), params={"alt": "media"}, headers=self._headers()
        )
        if response.status_code == 404:
            return None
        self._raise(response)
        return Blob(response.content, int(response.headers["x-goog-generation"]))

    def put(self, key: str, data: bytes, if_generation_match: int | None = None) -> int:
        params: dict[str, str | int] = {"uploadType": "media", "name": key}
        if if_generation_match is not None:
            params["ifGenerationMatch"] = if_generation_match
        response = self._client.post(
            f"{self._endpoint}/upload/storage/v1/b/{self.bucket}/o",
            params=params,
            content=data,
            headers={**self._headers(), "content-type": "application/octet-stream"},
        )
        self._raise(response)
        return int(response.json()["generation"])

    def delete(self, key: str, if_generation_match: int | None = None) -> bool:
        params = {} if if_generation_match is None else {"ifGenerationMatch": if_generation_match}
        response = self._client.delete(
            self._object_url(key), params=params, headers=self._headers()
        )
        if response.status_code == 404:
            return False
        self._raise(response)
        return True

    def list(self, prefix: str) -> list[str]:
        names: list[str] = []
        page: str | None = None
        while True:
            params = {"prefix": prefix, "fields": "items(name),nextPageToken"}
            if page:
                params["pageToken"] = page
            response = self._client.get(
                f"{self._endpoint}/storage/v1/b/{self.bucket}/o",
                params=params,
                headers=self._headers(),
            )
            self._raise(response)
            body = response.json()
            names += [item["name"] for item in body.get("items", [])]
            page = body.get("nextPageToken")
            if not page:
                return sorted(names)


def store_from_url(url: str, token: Callable[[], str] | None = None) -> BlobStore:
    """`gs://bucket` or `file:///path` (CO_SCIENTIST_HOSTED_STORE)."""
    if url.startswith("gs://"):
        if token is None:
            from co_scientist.providers.vertex_auth import GoogleTokenSource

            token = GoogleTokenSource().token_sync
        return GcsBlobStore(url.removeprefix("gs://").strip("/"), token=token)
    if url.startswith("file://"):
        return LocalBlobStore(Path(url.removeprefix("file://")))
    raise ValueError(f"unsupported store {url!r}: use gs://BUCKET or file:///PATH")
