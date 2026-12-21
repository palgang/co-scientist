"""Scholarly API labels, OpenAlex and merging (specs/007 FR-006, FR-008, FR-009, FR-013)."""

from __future__ import annotations

import httpx

from co_scientist.literature.scholarly_api import ARXIV, EUROPE_PMC, OPENALEX, ScholarlyApiSource
from co_scientist.models.telemetry import SourceKind

PMC = {
    "resultList": {
        "result": [
            {
                "source": "MED",
                "pmid": "111",
                "doi": "10.1234/Journal.1",
                "title": "Journal paper",
                "journalTitle": "J Biol",
                "pubYear": "2020",
                "pubTypeList": {"pubType": ["Journal Article"]},
            },
            {
                "source": "PPR",
                "id": "PPR9",
                "title": "Preprint on Europe PMC",
                "pubTypeList": {"pubType": ["Preprint"]},
            },
            {
                "source": "MED",
                "pmid": "222",
                "doi": "10.1234/retracted",
                "title": "Withdrawn work",
                "pubTypeList": {"pubType": ["Journal Article", "Retracted Publication"]},
            },
        ]
    }
}

OPENALEX_WORKS = {
    "results": [
        {
            "id": "https://openalex.org/W1",
            "doi": "https://doi.org/10.1234/journal.1",  # also found by Europe PMC
            "display_name": "Journal paper",
            "type": "article",
            "publication_year": 2020,
            "is_retracted": False,
            "primary_location": {"source": {"type": "journal", "display_name": "J Biol"}},
        },
        {
            "id": "https://openalex.org/W2",
            "doi": "https://doi.org/10.5555/conf.2",
            "display_name": "Conference paper",
            "type": "article",
            "publication_year": 2021,
            "is_retracted": True,
            "primary_location": {
                "source": {"type": "conference", "display_name": "Proc X"},
                "landing_page_url": "https://proc.example/2",
            },
            "abstract_inverted_index": {"Results": [0], "hold": [1], "up.": [2]},
        },
        {
            "id": "https://openalex.org/W3",
            "doi": None,
            "display_name": "Repository copy",
            "type": "article",
            "primary_location": {
                "source": {"type": "repository", "display_name": "Zenodo"},
                "landing_page_url": "https://zenodo.example/3",
            },
        },
        {
            "id": "https://openalex.org/W4",
            "doi": "https://doi.org/10.1101/2024.1",
            "display_name": "Typed preprint",
            "type": "preprint",
            "primary_location": None,
        },
        {
            "id": "https://openalex.org/W5",
            "display_name": "Dataset",
            "type": "dataset",
            "primary_location": {"source": {"type": "metadata"}},
        },
    ]
}

ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry><id>http://arxiv.org/abs/2401.00001v1</id><title>An arXiv paper</title>
  <summary>Abstract.</summary></entry>
</feed>
"""


class Services:
    def __init__(self, fail: set[str] | None = None) -> None:
        self.fail = fail or set()
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        for name, prefix, body in (
            ("pmc", EUROPE_PMC, PMC),
            ("openalex", OPENALEX, OPENALEX_WORKS),
            ("arxiv", ARXIV, ATOM),
        ):
            if url.startswith(prefix):
                if name in self.fail:
                    return httpx.Response(429 if name == "openalex" else 503)
                if isinstance(body, str):
                    return httpx.Response(200, text=body)
                return httpx.Response(200, json=body)
        return httpx.Response(404)

    def source(self, key: str | None = None) -> ScholarlyApiSource:
        client = httpx.AsyncClient(transport=httpx.MockTransport(self))
        return ScholarlyApiSource(client=client, openalex_api_key=key)


async def test_every_hit_is_labelled() -> None:
    hits = await Services().source().search("q", 20)
    by_title = {h.title.split(" (")[0]: h for h in hits}
    journal = by_title["Journal paper"]
    assert (journal.kind, journal.retracted, journal.doi) == (
        SourceKind.PEER_REVIEWED,
        False,
        "10.1234/journal.1",
    )
    assert by_title["Preprint on Europe PMC"].kind == SourceKind.PREPRINT
    assert by_title["Withdrawn work"].retracted
    conference = by_title["Conference paper"]
    assert (conference.kind, conference.retracted) == (SourceKind.PEER_REVIEWED, True)
    assert conference.url == "https://doi.org/10.5555/conf.2"
    assert conference.excerpt == "Results hold up."
    repository = by_title["Repository copy"]
    assert (repository.kind, repository.url, repository.doi) == (
        SourceKind.PREPRINT,
        "https://zenodo.example/3",
        None,
    )
    assert by_title["Typed preprint"].kind == SourceKind.PREPRINT
    assert by_title["Dataset"].kind == SourceKind.UNKNOWN
    assert by_title["Dataset"].url == "https://openalex.org/W5"
    assert by_title["An arXiv paper"].kind == SourceKind.PREPRINT
    # The service each hit came from is recorded (issue #44, part 4).
    assert journal.retrieved_from == "Europe PMC"
    assert conference.retrieved_from == "OpenAlex"
    assert by_title["An arXiv paper"].retrieved_from == "arXiv"


async def test_a_work_two_services_return_appears_once() -> None:
    hits = await Services().source().search("q", 20)
    assert [h.doi for h in hits].count("10.1234/journal.1") == 1


async def test_results_are_shared_between_services() -> None:
    """With a small limit every service still contributes (round-robin, duplicates skipped)."""
    hits = await Services().source().search("q", 4)
    assert [h.title.split(" (")[0] for h in hits] == [
        "Journal paper",  # Europe PMC; OpenAlex's copy of it is skipped
        "An arXiv paper",
        "Preprint on Europe PMC",
        "Conference paper",  # OpenAlex
    ]


async def test_a_failing_service_leaves_the_others() -> None:
    services = Services(fail={"openalex"})
    hits = await services.source().search("q", 20)
    assert hits and not any("Conference paper" in h.title for h in hits)


async def test_openalex_key_is_sent_only_when_set() -> None:
    without = Services()
    await without.source().search("q", 5)
    with_key = Services()
    await with_key.source("secret-key").search("q", 5)

    def openalex(services: Services) -> httpx.Request:
        return next(r for r in services.requests if str(r.url).startswith(OPENALEX))

    assert "api_key" not in openalex(without).url.params
    assert openalex(with_key).url.params["api_key"] == "secret-key"
    assert openalex(with_key).url.params["search"] == "q"


async def test_openalex_key_never_appears_in_errors() -> None:
    """A refused or failed OpenAlex request must not leak the key (FR-013; PR #46 review)."""
    import pytest

    from co_scientist.providers.base import ProviderError

    def refuse(request: httpx.Request) -> httpx.Response:
        if str(request.url).startswith(OPENALEX):
            return httpx.Response(429)
        return httpx.Response(503)

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}", request=request)

    for handler in (refuse, unreachable):
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        source = ScholarlyApiSource(client=client, openalex_api_key="secret-key")
        with pytest.raises(ProviderError) as caught:
            await source.search("q", 5)
        assert "secret-key" not in str(caught.value)
        assert "OpenAlex" in str(caught.value)


async def test_openalex_key_is_redacted_from_request_logs(caplog) -> None:  # type: ignore[no-untyped-def]
    """httpx logs every request URL at INFO, which the hosted worker keeps (PR #46 review)."""
    import logging

    caplog.set_level(logging.INFO)
    await Services().source("secret-key").search("q", 5)
    messages = [r.getMessage() for r in caplog.records]
    [openalex] = [m for m in messages if m.startswith(f"HTTP Request: GET {OPENALEX}?")]
    assert "api_key=REDACTED" in openalex
    assert not any("secret-key" in m for m in messages)
