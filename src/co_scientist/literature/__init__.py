"""Literature sources and the tools agents use to search them (research.md R4)."""

from __future__ import annotations

import json
import os
from typing import Any

from co_scientist.literature.credibility import (
    classify_url,
    doi_from_url,
    normalize_doi,
    type_label,
)
from co_scientist.models.run import LiteratureSettings, LiteratureSourceKind
from co_scientist.models.telemetry import SourceRecord
from co_scientist.providers.base import CitationVerifier, LiteratureSource, SourceRef, ToolSpec
from co_scientist.providers.tool_loop import ToolExecutor

BUILTIN_TOOLS = [
    ToolSpec(name="web_search", description="Search the web", builtin="web_search"),
    ToolSpec(name="web_fetch", description="Fetch a web page", builtin="web_fetch"),
]


def build_source(
    kind: LiteratureSourceKind, settings: LiteratureSettings
) -> LiteratureSource | None:
    if kind == LiteratureSourceKind.SCHOLARLY_API:
        from co_scientist.literature.scholarly_api import ScholarlyApiSource

        # The key is read from the environment and never stored (specs/007 FR-013).
        return ScholarlyApiSource(openalex_api_key=os.environ.get(settings.openalex_api_key_env))
    if kind == LiteratureSourceKind.LOCAL_CORPUS:
        from co_scientist.literature.local_corpus import LocalCorpusSource

        assert settings.corpus_dir is not None
        return LocalCorpusSource(settings.corpus_dir)
    return None


def build_verifier(settings: LiteratureSettings) -> CitationVerifier | None:
    """The run's DOI checker, or None when DOI checks are off (specs/007 FR-012)."""
    if not settings.checks_dois:
        return None
    from co_scientist.literature.crossref import CrossrefVerifier

    return CrossrefVerifier(contact_email=settings.contact_email)


class SourceCollector:
    """Collects sources a task retrieved, so citations can be checked against them (FR-020)."""

    def __init__(self, run_id: str) -> None:
        self.run_id = run_id
        self.records: dict[str, SourceRecord] = {}
        self._by_url: dict[str, str] = {}

    def add(self, ref: SourceRef) -> SourceRecord:
        existing = self._by_url.get(ref.url)
        if existing:
            record = self.records[existing]
            if ref.excerpt and not record.excerpt:
                record.excerpt = ref.excerpt
            return record
        record = SourceRecord(
            run_id=self.run_id,
            url=ref.url,
            title=ref.title,
            excerpt=ref.excerpt[:4000],
            # specs/007: the source's own label, else one from its address (research.md R3).
            kind=ref.kind or classify_url(ref.url),
            retracted=ref.retracted,
            doi=normalize_doi(ref.doi) or doi_from_url(ref.url),
            retrieved_from=ref.retrieved_from,
        )
        self.records[record.id] = record
        self._by_url[ref.url] = record.id
        return record

    def adopt(self, record: SourceRecord) -> SourceRecord:
        """Make an already stored source citable, keeping its id (e.g. a parent's citations)."""
        existing = self._by_url.get(record.url)
        if existing:
            return self.records[existing]
        self.records[record.id] = record
        self._by_url[record.url] = record.id
        return record

    def add_all(self, refs: list[SourceRef]) -> None:
        for ref in refs:
            self.add(ref)

    def resolve(self, cited: list[str]) -> tuple[list[str], list[str]]:
        """Map cited ids or URLs to retrieved source ids. Returns (resolved, dropped)."""
        resolved: list[str] = []
        dropped: list[str] = []
        for item in cited:
            key = item.strip()
            source_id = key if key in self.records else self._by_url.get(key)
            if source_id is None:
                dropped.append(key)
            elif source_id not in resolved:
                resolved.append(source_id)
        return resolved, dropped

    def render(self, records: list[SourceRecord] | None = None) -> str:
        """Render the given records, or all of them, for a prompt."""
        shown = list(self.records.values()) if records is None else records
        if not shown:
            return "(no sources retrieved)"
        return "\n\n".join(
            f"[{r.id}] {r.title or r.url}\nType: {type_label(r)}\nURL: {r.url}\n{r.excerpt[:1500]}"
            for r in shown
        )


def _hits_json(records: list[SourceRecord]) -> str:
    return json.dumps(
        [
            {
                "source_id": r.id,
                "title": r.title,
                "url": r.url,
                "type": r.kind.value,
                "retracted": r.retracted,
                "excerpt": r.excerpt[:1500],
            }
            for r in records
        ]
    )


def client_tools(
    source: LiteratureSource, collector: SourceCollector, max_results: int
) -> tuple[list[ToolSpec], dict[str, ToolExecutor]]:
    """`literature_search` and `literature_fetch` tools backed by a client-side source."""
    specs = [
        ToolSpec(
            name="literature_search",
            description=(
                f"Search scientific literature ({source.name}). Returns source_id, title, URL "
                "and excerpt for each hit. Cite sources by source_id."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
        ),
        ToolSpec(
            name="literature_fetch",
            description="Read more of a source returned by literature_search, by source_id.",
            parameters={
                "type": "object",
                "properties": {"source_id": {"type": "string"}},
                "required": ["source_id"],
                "additionalProperties": False,
            },
        ),
    ]

    async def search(args: dict[str, Any]) -> str:
        query = str(args.get("query", "")).strip()
        if not query:
            raise ValueError("query must not be empty")
        hits = await source.search(query, max_results)
        return _hits_json([collector.add(h) for h in hits])

    async def fetch(args: dict[str, Any]) -> str:
        source_id = str(args.get("source_id", ""))
        record = collector.records.get(source_id)
        if record is None:
            raise ValueError(f"unknown source_id {source_id!r}; search first")
        full = await source.fetch(record.url)
        collector.add(SourceRef(url=record.url, title=record.title, excerpt=full.excerpt))
        return _hits_json([collector.records[source_id]])

    return specs, {"literature_search": search, "literature_fetch": fetch}
