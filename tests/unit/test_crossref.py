"""Crossref DOI checks (specs/007 FR-010, FR-011, FR-013; research.md R5)."""

from __future__ import annotations

import asyncio

import httpx

from co_scientist.literature.crossref import CROSSREF, CrossrefVerifier
from co_scientist.models.telemetry import DoiCheck, SourceKind

WORKS = {
    "10.1234/match": {"title": ["Gut microbes and mood"], "type": "journal-article"},
    "10.1234/preprint": {"title": ["A posted preprint"], "type": "posted-content"},
    "10.1234/data": {"title": ["A dataset"], "type": "dataset"},
}


class Crossref:
    def __init__(self, status: int | None = None, delay: float = 0.0) -> None:
        self.status = status
        self.delay = delay
        self.requests: list[httpx.Request] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.status is not None:
            return httpx.Response(self.status)
        doi = request.url.path.removeprefix("/works/")
        work = WORKS.get(doi)
        if work is None:
            return httpx.Response(404, text="Resource not found.")
        return httpx.Response(200, json={"status": "ok", "message": work})

    def verifier(self, contact_email: str = "") -> CrossrefVerifier:
        client = httpx.AsyncClient(transport=httpx.MockTransport(self))
        return CrossrefVerifier(client=client, contact_email=contact_email)


async def test_matching_title_is_verified_and_typed() -> None:
    result = await Crossref().verifier().check("10.1234/match", "Gut microbes and mood (J, 2020)")
    assert (result.check, result.kind, result.error) == (
        DoiCheck.VERIFIED,
        SourceKind.PEER_REVIEWED,
        None,
    )


async def test_other_title_is_a_mismatch() -> None:
    result = await Crossref().verifier().check("10.1234/match", "Soil bacteria in winter")
    assert result.check == DoiCheck.MISMATCH


async def test_unknown_doi_is_not_found() -> None:
    result = await Crossref().verifier().check("10.1234/missing", "Anything")
    assert (result.check, result.kind) == (DoiCheck.NOT_FOUND, None)


async def test_crossref_types_map_to_source_kinds() -> None:
    verifier = Crossref().verifier()
    assert (await verifier.check("10.1234/preprint", "A posted preprint")).kind == (
        SourceKind.PREPRINT
    )
    assert (await verifier.check("10.1234/data", "A dataset")).kind is None


async def test_errors_leave_the_doi_not_checked() -> None:
    for status in (500, 429):
        result = await Crossref(status=status).verifier().check("10.1234/match", "t")
        assert result.check == DoiCheck.NOT_CHECKED
        assert result.error and str(status) in result.error


async def test_network_failure_leaves_the_doi_not_checked() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out", request=request)

    verifier = CrossrefVerifier(client=httpx.AsyncClient(transport=httpx.MockTransport(boom)))
    result = await verifier.check("10.1234/match", "t")
    assert result.check == DoiCheck.NOT_CHECKED
    assert result.error


async def test_mailto_is_sent_only_when_configured() -> None:
    without, with_contact = Crossref(), Crossref()
    await without.verifier().check("10.1234/match", "t")
    await with_contact.verifier("lab@example.org").check("10.1234/match", "t")
    assert "mailto" not in without.requests[0].url.params
    assert with_contact.requests[0].url.params["mailto"] == "lab@example.org"
    assert str(without.requests[0].url).startswith(CROSSREF)


async def test_each_doi_is_requested_once_even_concurrently() -> None:
    """FR-010: at most one request per DOI per run, shared by concurrent tasks."""
    crossref = Crossref(delay=0.01)
    verifier = crossref.verifier()
    results = await asyncio.gather(
        verifier.check("10.1234/match", "Gut microbes and mood"),
        verifier.check("10.1234/match", "Soil bacteria in winter"),
        verifier.check("10.1234/match", "Gut microbes and mood"),
    )
    assert len(crossref.requests) == 1
    assert [r.check for r in results] == [DoiCheck.VERIFIED, DoiCheck.MISMATCH, DoiCheck.VERIFIED]


def test_build_verifier_follows_the_doi_check_setting(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """FR-012: on for network literature, off for a local corpus, explicit setting wins."""
    from co_scientist.literature import build_verifier
    from co_scientist.models.run import LiteratureSettings

    assert isinstance(build_verifier(LiteratureSettings()), CrossrefVerifier)
    local = LiteratureSettings(source="local_corpus", corpus_dir=tmp_path)
    assert build_verifier(local) is None
    assert build_verifier(LiteratureSettings(verify_dois=False)) is None
