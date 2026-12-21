"""Check cited DOIs against Crossref (specs/007 FR-010, FR-011; research.md R5).

Crossref is used for checking only, never for search. Each DOI is looked up once per verifier,
which the supervisor creates once per run, so concurrent tasks share one request.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from urllib.parse import quote

import httpx

from co_scientist.literature.credibility import crossref_kind, title_matches
from co_scientist.models.telemetry import DoiCheck
from co_scientist.providers.base import DoiResult

CROSSREF = "https://api.crossref.org/works/"


@dataclass(frozen=True)
class _Lookup:
    found: bool
    title: str = ""
    work_type: str = ""
    error: str | None = None


class CrossrefVerifier:
    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        timeout: float = 15.0,
        contact_email: str = "",
    ) -> None:
        self._client = client or httpx.AsyncClient(timeout=timeout, follow_redirects=True)
        # Only a configured address is sent; there is no built-in default (FR-013).
        self._params = {"mailto": contact_email} if contact_email else {}
        self._lookups: dict[str, asyncio.Task[_Lookup]] = {}

    async def _lookup(self, doi: str) -> _Lookup:
        try:
            response = await self._client.get(CROSSREF + quote(doi, safe="/"), params=self._params)
        except httpx.HTTPError as exc:
            return _Lookup(found=False, error=f"{type(exc).__name__}: {exc}")
        if response.status_code == 404:
            return _Lookup(found=False)
        if response.status_code != 200:
            return _Lookup(found=False, error=f"Crossref answered {response.status_code}")
        try:
            message = response.json().get("message") or {}
            title = " ".join(str(t) for t in message.get("title") or [])
            return _Lookup(found=True, title=title, work_type=str(message.get("type") or ""))
        except ValueError as exc:
            return _Lookup(found=False, error=f"unreadable Crossref answer: {exc}")

    async def check(self, doi: str, title: str) -> DoiResult:
        key = doi.lower()
        task = self._lookups.get(key)
        if task is None:
            task = asyncio.ensure_future(self._lookup(key))
            self._lookups[key] = task
        lookup = await asyncio.shield(task)
        if lookup.error is not None:
            return DoiResult(check=DoiCheck.NOT_CHECKED, error=lookup.error)
        if not lookup.found:
            return DoiResult(check=DoiCheck.NOT_FOUND)
        check = DoiCheck.VERIFIED if title_matches(lookup.title, title) else DoiCheck.MISMATCH
        return DoiResult(check=check, kind=crossref_kind(lookup.work_type))
