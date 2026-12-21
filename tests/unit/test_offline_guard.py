"""The suite is offline: httpx cannot reach anything but local stub servers (constitution V)."""

from __future__ import annotations

import httpx
import pytest

from tests.conftest import NetworkBlockedError


async def test_outside_hosts_are_refused() -> None:
    async with httpx.AsyncClient() as client:
        with pytest.raises(NetworkBlockedError, match="api.openalex.org"):
            await client.get("https://api.openalex.org/works")


def test_outside_hosts_are_refused_for_sync_clients() -> None:
    with httpx.Client() as client, pytest.raises(NetworkBlockedError, match="api.crossref.org"):
        client.get("https://api.crossref.org/works/10.1/x")
