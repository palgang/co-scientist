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


@pytest.fixture
def memory(tmp_path: Path) -> Iterator[SQLiteMemory]:
    store = SQLiteMemory(tmp_path / "test.db")
    yield store
    store.close()
