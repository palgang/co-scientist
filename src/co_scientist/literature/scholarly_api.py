"""Open scholarly APIs: Europe PMC, OpenAlex and arXiv (research.md R4; specs/007).

Works with any model. Each hit carries its type (peer-reviewed or preprint), a retraction flag
and its DOI where the service reports them.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

import httpx
from defusedxml import ElementTree as SafeET

from co_scientist.literature.credibility import normalize_doi
from co_scientist.models.telemetry import SourceKind
from co_scientist.providers.base import ProviderError, SourceRef

EUROPE_PMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
OPENALEX = "https://api.openalex.org/works"
ARXIV = "https://export.arxiv.org/api/query"
_ATOM = {"a": "http://www.w3.org/2005/Atom"}
_OPENALEX_FIELDS = (
    "id,doi,display_name,type,publication_year,is_retracted,primary_location,"
    "abstract_inverted_index"
)
RETRACTED_PUB_TYPE = "retracted publication"
MAX_EXCERPT = 4000


_API_KEY = re.compile(r"(api_key=)[^&\s\"']+")


class _RedactApiKey(logging.Filter):
    """httpx logs each request URL at INFO; the OpenAlex key is a query parameter (FR-013)."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if "api_key=" in message:
            record.msg, record.args = _API_KEY.sub(r"\1REDACTED", message), None
        return True


_HTTPX_LOGGER = logging.getLogger("httpx")
if not any(isinstance(f, _RedactApiKey) for f in _HTTPX_LOGGER.filters):
    _HTTPX_LOGGER.addFilter(_RedactApiKey())


def _abstract(inverted: dict[str, list[int]] | None) -> str:
    """OpenAlex publishes abstracts as word -> positions; rebuild the text."""
    if not inverted:
        return ""
    positions = [(p, word) for word, places in inverted.items() for p in places]
    return " ".join(word for _, word in sorted(positions))[:MAX_EXCERPT]


def _openalex_kind(work: dict[str, Any]) -> SourceKind:
    if work.get("type") in ("preprint", "posted-content"):
        return SourceKind.PREPRINT
    location = work.get("primary_location") or {}
    host_type = (location.get("source") or {}).get("type")
    if host_type in ("journal", "conference"):
        return SourceKind.PEER_REVIEWED
    if host_type == "repository":
        return SourceKind.PREPRINT
    return SourceKind.UNKNOWN


class ScholarlyApiSource:
    name = "Europe PMC, OpenAlex and arXiv"

    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        timeout: float = 30.0,
        openalex_api_key: str | None = None,
    ) -> None:
        self._client = client or httpx.AsyncClient(timeout=timeout, follow_redirects=True)
        self._openalex_api_key = openalex_api_key or None
        self._cache: dict[str, SourceRef] = {}

    async def _europe_pmc(self, query: str, limit: int) -> list[SourceRef]:
        response = await self._client.get(
            EUROPE_PMC,
            params={"query": query, "format": "json", "pageSize": limit, "resultType": "core"},
        )
        response.raise_for_status()
        hits: list[SourceRef] = []
        for item in response.json().get("resultList", {}).get("result", []):
            doi = normalize_doi(item.get("doi"))
            pmid = item.get("pmid")
            if doi:
                url = f"https://doi.org/{doi}"
            elif pmid:
                url = f"https://europepmc.org/article/MED/{pmid}"
            else:
                url = f"https://europepmc.org/article/{item.get('source', 'MED')}/{item.get('id')}"
            meta = ", ".join(str(x) for x in (item.get("journalTitle"), item.get("pubYear")) if x)
            excerpt = (item.get("abstractText") or "").strip()
            pub_types = (item.get("pubTypeList") or {}).get("pubType") or []
            if isinstance(pub_types, str):
                pub_types = [pub_types]
            hits.append(
                SourceRef(
                    url=url,
                    title=(item.get("title") or "").strip() + (f" ({meta})" if meta else ""),
                    excerpt=excerpt,
                    # Europe PMC's PPR source is its preprint collection.
                    kind=SourceKind.PREPRINT
                    if item.get("source") == "PPR"
                    else SourceKind.PEER_REVIEWED,
                    retracted=any(str(t).lower() == RETRACTED_PUB_TYPE for t in pub_types),
                    doi=doi,
                    retrieved_from="Europe PMC",
                )
            )
        return hits

    async def _openalex(self, query: str, limit: int) -> list[SourceRef]:
        params: dict[str, Any] = {"search": query, "per-page": limit, "select": _OPENALEX_FIELDS}
        if self._openalex_api_key:
            params["api_key"] = self._openalex_api_key
        # Errors are re-raised without the request URL, which carries the API key.
        try:
            response = await self._client.get(OPENALEX, params=params)
        except httpx.HTTPError as exc:
            raise ProviderError(f"OpenAlex request failed ({type(exc).__name__})", True) from None
        if not response.is_success:
            raise ProviderError(f"OpenAlex answered {response.status_code}", True)
        hits: list[SourceRef] = []
        for work in response.json().get("results", []):
            doi = normalize_doi(work.get("doi"))
            location = work.get("primary_location") or {}
            url = (
                f"https://doi.org/{doi}"
                if doi
                else location.get("landing_page_url") or work.get("id") or ""
            )
            if not url:
                continue
            venue = (location.get("source") or {}).get("display_name")
            meta = ", ".join(str(x) for x in (venue, work.get("publication_year")) if x)
            title = (work.get("display_name") or "").strip()
            hits.append(
                SourceRef(
                    url=url,
                    title=title + (f" ({meta})" if meta else ""),
                    excerpt=_abstract(work.get("abstract_inverted_index")),
                    kind=_openalex_kind(work),
                    retracted=bool(work.get("is_retracted")),
                    doi=doi,
                    retrieved_from="OpenAlex",
                )
            )
        return hits

    async def _arxiv(self, query: str, limit: int) -> list[SourceRef]:
        response = await self._client.get(
            ARXIV, params={"search_query": f"all:{query}", "max_results": limit}
        )
        response.raise_for_status()
        # Untrusted network input: defusedxml refuses entity declarations and external
        # references instead of expanding them (DefusedXmlException, a ValueError).
        root = SafeET.fromstring(response.text)
        hits: list[SourceRef] = []
        for entry in root.findall("a:entry", _ATOM):
            url = (entry.findtext("a:id", default="", namespaces=_ATOM) or "").strip()
            title = " ".join(
                (entry.findtext("a:title", default="", namespaces=_ATOM) or "").split()
            )
            summary = " ".join(
                (entry.findtext("a:summary", default="", namespaces=_ATOM) or "").split()
            )
            if url:
                hits.append(
                    SourceRef(
                        url=url,
                        title=f"{title} (arXiv)",
                        excerpt=summary,
                        kind=SourceKind.PREPRINT,
                        retrieved_from="arXiv",
                    )
                )
        return hits

    async def search(self, query: str, limit: int) -> list[SourceRef]:
        # A little over a third each, so de-duplication still leaves `limit` hits.
        per_source = -(-limit // 3) + 1
        results = await asyncio.gather(
            self._europe_pmc(query, per_source),
            self._openalex(query, per_source),
            self._arxiv(query, per_source),
            return_exceptions=True,
        )
        lists: list[list[SourceRef]] = []
        errors: list[str] = []
        for result in results:
            if isinstance(result, BaseException):
                errors.append(str(result))
            else:
                lists.append(result)
        if not any(lists) and errors:
            raise ProviderError(f"literature search failed: {'; '.join(errors)}", True)
        hits: list[SourceRef] = []
        seen: set[str] = set()
        # Round-robin, so every service that answered contributes to a small limit.
        for rank in range(max((len(x) for x in lists), default=0)):
            for service_hits in lists:
                if rank >= len(service_hits):
                    continue
                hit = service_hits[rank]
                key = hit.doi or hit.url
                if key in seen:
                    continue
                seen.add(key)
                hits.append(hit)
        for hit in hits:
            self._cache[hit.url] = hit
        return hits[:limit]

    async def fetch(self, ref: str) -> SourceRef:
        if ref in self._cache:
            return self._cache[ref]
        raise ValueError(f"source {ref!r} was not returned by a search")
