"""Local paper corpus with BM25 search: no network access, for air-gapped runs (FR-024)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from rank_bm25 import BM25Okapi

from co_scientist.models.telemetry import SourceKind
from co_scientist.providers.base import SourceRef

CHUNK_CHARS = 1_500
_TOKEN = re.compile(r"[a-z0-9]+")
SUFFIXES = {".txt", ".md", ".pdf"}


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def _read(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    return path.read_text(errors="replace")


@dataclass
class _Chunk:
    url: str
    title: str
    text: str


class LocalCorpusSource:
    name = "local paper corpus"

    def __init__(self, corpus_dir: Path) -> None:
        self.corpus_dir = Path(corpus_dir)
        if not self.corpus_dir.is_dir():
            raise ValueError(f"literature corpus_dir does not exist: {self.corpus_dir}")
        self._chunks: list[_Chunk] = []
        for path in sorted(self.corpus_dir.rglob("*")):
            if path.suffix.lower() not in SUFFIXES or not path.is_file():
                continue
            text = _read(path)
            for index, start in enumerate(range(0, max(len(text), 1), CHUNK_CHARS)):
                piece = text[start : start + CHUNK_CHARS].strip()
                if piece:
                    self._chunks.append(
                        _Chunk(
                            url=f"{path.resolve().as_uri()}#chunk={index}",
                            title=path.stem,
                            text=piece,
                        )
                    )
        self._index = (
            BM25Okapi([_tokens(c.text) or ["_"] for c in self._chunks]) if self._chunks else None
        )

    async def search(self, query: str, limit: int) -> list[SourceRef]:
        if self._index is None:
            return []
        terms = set(_tokens(query))
        if not terms:
            return []
        scores = self._index.get_scores(list(terms))
        # BM25 scores a term that occurs in every document at or below zero, so relevance is
        # decided by term overlap and the scores only order the hits.
        candidates = [i for i, chunk in enumerate(self._chunks) if terms & set(_tokens(chunk.text))]
        ranked = sorted(candidates, key=lambda i: -scores[i])
        return [
            SourceRef(
                url=self._chunks[i].url,
                title=self._chunks[i].title,
                excerpt=self._chunks[i].text,
                kind=SourceKind.LOCAL,
                retrieved_from="local corpus",
            )
            for i in ranked[:limit]
        ]

    async def fetch(self, ref: str) -> SourceRef:
        for chunk in self._chunks:
            if chunk.url == ref:
                return SourceRef(url=chunk.url, title=chunk.title, excerpt=chunk.text)
        raise ValueError(f"unknown corpus source {ref!r}")
