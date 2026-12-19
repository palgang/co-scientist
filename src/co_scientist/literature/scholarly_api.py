"""Open scholarly APIs: Europe PMC and arXiv (research.md R4). Works with any model."""

from __future__ import annotations

import asyncio

import httpx
from defusedxml import ElementTree as SafeET

from co_scientist.providers.base import ProviderError, SourceRef

EUROPE_PMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
ARXIV = "https://export.arxiv.org/api/query"
_ATOM = {"a": "http://www.w3.org/2005/Atom"}


class ScholarlyApiSource:
    name = "Europe PMC and arXiv"

    def __init__(self, client: httpx.AsyncClient | None = None, timeout: float = 30.0) -> None:
        self._client = client or httpx.AsyncClient(timeout=timeout, follow_redirects=True)
        self._cache: dict[str, SourceRef] = {}

    async def _europe_pmc(self, query: str, limit: int) -> list[SourceRef]:
        response = await self._client.get(
            EUROPE_PMC,
            params={"query": query, "format": "json", "pageSize": limit, "resultType": "core"},
        )
        response.raise_for_status()
        hits: list[SourceRef] = []
        for item in response.json().get("resultList", {}).get("result", []):
            doi = item.get("doi")
            pmid = item.get("pmid")
            if doi:
                url = f"https://doi.org/{doi}"
            elif pmid:
                url = f"https://europepmc.org/article/MED/{pmid}"
            else:
                url = f"https://europepmc.org/article/{item.get('source', 'MED')}/{item.get('id')}"
            meta = ", ".join(str(x) for x in (item.get("journalTitle"), item.get("pubYear")) if x)
            excerpt = (item.get("abstractText") or "").strip()
            hits.append(
                SourceRef(
                    url=url,
                    title=(item.get("title") or "").strip() + (f" ({meta})" if meta else ""),
                    excerpt=excerpt,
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
                hits.append(SourceRef(url=url, title=f"{title} (arXiv)", excerpt=summary))
        return hits

    async def search(self, query: str, limit: int) -> list[SourceRef]:
        per_source = max(1, (limit + 1) // 2)
        results = await asyncio.gather(
            self._europe_pmc(query, per_source),
            self._arxiv(query, per_source),
            return_exceptions=True,
        )
        hits: list[SourceRef] = []
        errors: list[str] = []
        for result in results:
            if isinstance(result, BaseException):
                errors.append(str(result))
            else:
                hits.extend(result)
        if not hits and errors:
            raise ProviderError(f"literature search failed: {'; '.join(errors)}", True)
        for hit in hits:
            self._cache[hit.url] = hit
        return hits[:limit]

    async def fetch(self, ref: str) -> SourceRef:
        if ref in self._cache:
            return self._cache[ref]
        raise ValueError(f"source {ref!r} was not returned by a search")
