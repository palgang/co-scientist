from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from co_scientist.memory.sqlite_store import SQLiteMemory

# Local stub servers must never go through an HTTP proxy.
for _var in ("NO_PROXY", "no_proxy"):
    os.environ[_var] = ",".join(filter(None, [os.environ.get(_var), "127.0.0.1", "localhost"]))

FIXTURES = Path(__file__).parent / "fixtures"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--live", action="store_true", help="run tests that call real model APIs")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--live"):
        return
    skip = pytest.mark.skip(reason="live test: pass --live to run")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


LOOPBACK = {"127.0.0.1", "localhost", "::1", "[::1]"}


class NetworkBlockedError(RuntimeError):
    """A test tried to reach a host other than a local stub server."""


@pytest.fixture(autouse=True)
def _offline(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the suite offline (constitution V): httpx may only reach local stub servers.

    The default literature source is the scholarly APIs (specs/007), so a test that does not
    choose a source would otherwise try Europe PMC, arXiv, OpenAlex and Crossref.
    """
    if "live" in request.keywords:
        return
    import httpx

    def guard(original):  # type: ignore[no-untyped-def]
        def check(self, request: httpx.Request):  # type: ignore[no-untyped-def]
            if request.url.host not in LOOPBACK:
                raise NetworkBlockedError(f"test tried to reach {request.url.host}")
            return original(self, request)

        return check

    def async_guard(original):  # type: ignore[no-untyped-def]
        async def check(self, request: httpx.Request):  # type: ignore[no-untyped-def]
            if request.url.host not in LOOPBACK:
                raise NetworkBlockedError(f"test tried to reach {request.url.host}")
            return await original(self, request)

        return check

    monkeypatch.setattr(
        httpx.HTTPTransport,
        "handle_request",
        guard(httpx.HTTPTransport.handle_request),
    )
    monkeypatch.setattr(
        httpx.AsyncHTTPTransport,
        "handle_async_request",
        async_guard(httpx.AsyncHTTPTransport.handle_async_request),
    )


@pytest.fixture
def memory(tmp_path: Path) -> Iterator[SQLiteMemory]:
    store = SQLiteMemory(tmp_path / "test.db")
    yield store
    store.close()
