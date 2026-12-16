"""Similarity backends for the Proximity agent (research.md R8).

Three backends, chosen by the capability check: embeddings from a configured embedding profile,
model-judged pairwise grouping for small pools, and TF-IDF as the dependency-free default.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Sequence
from typing import Protocol

from co_scientist.models.hypothesis import Hypothesis

# Cosine similarity at or above this threshold puts two hypotheses in one cluster.
CLUSTER_THRESHOLD = 0.55
# At or above this, they are near-duplicates.
DUPLICATE_THRESHOLD = 0.85


class SimilarityBackend(Protocol):
    name: str

    async def similarities(self, hypotheses: Sequence[Hypothesis]) -> list[list[float]]:
        """A symmetric matrix of pairwise similarities in [0, 1], 1.0 on the diagonal."""


def _text(h: Hypothesis) -> str:
    return f"{h.title}\n{h.summary}\n{h.rationale}"


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


def _tfidf_matrix(texts: list[str]) -> list[list[float]]:
    from sklearn.feature_extraction.text import TfidfVectorizer

    try:
        matrix = TfidfVectorizer(stop_words="english").fit_transform(texts)
    except ValueError:
        # Every term was a stop word; fall back to raw terms.
        matrix = TfidfVectorizer().fit_transform(texts)
    # Rows are already L2-normalized, so the sparse product is the cosine matrix. Only the
    # N x N result is densified, never the N x vocabulary matrix.
    product = (matrix @ matrix.T).toarray()
    return [[min(1.0, max(0.0, float(v))) for v in row] for row in product]


def _cosine_matrix(vectors: list[list[float]]) -> list[list[float]]:
    import numpy as np

    array = np.asarray(vectors, dtype=float)
    norms = np.linalg.norm(array, axis=1, keepdims=True)
    unit = np.divide(array, norms, out=np.zeros_like(array), where=norms > 0)
    product = unit @ unit.T
    return [[float(v) for v in row] for row in product]


class TfidfSimilarity:
    """Lexical similarity. The default backend and the one tests use."""

    name = "tf-idf"

    async def similarities(self, hypotheses: Sequence[Hypothesis]) -> list[list[float]]:
        if not hypotheses:
            return []
        texts = [_text(h) for h in hypotheses]
        # Off the event loop, so a large pool does not stall the supervisor.
        return await asyncio.to_thread(_tfidf_matrix, texts)


class Embedder(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class EmbeddingSimilarity:
    """Cosine similarity over embeddings from a configured embedding profile.

    The embedder is metered (`providers.registry.EmbeddingClient`), so each call is recorded
    as a ModelCallRecord and counted against the run budget.
    """

    name = "embeddings"

    def __init__(self, embedder: Embedder) -> None:
        self.embedder = embedder

    async def similarities(self, hypotheses: Sequence[Hypothesis]) -> list[list[float]]:
        if not hypotheses:
            return []
        vectors = await self.embedder.embed([_text(h) for h in hypotheses])
        return await asyncio.to_thread(_cosine_matrix, vectors)


def cluster_from_similarities(
    hypotheses: Sequence[Hypothesis],
    matrix: Sequence[Sequence[float]],
    threshold: float = CLUSTER_THRESHOLD,
    duplicate_threshold: float = DUPLICATE_THRESHOLD,
) -> tuple[list[list[int]], list[tuple[int, int]]]:
    """Single-link agglomerative grouping. Returns member index groups and duplicate pairs."""
    n = len(hypotheses)
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        a, b = find(i), find(j)
        if a != b:
            parent[max(a, b)] = min(a, b)

    duplicates: list[tuple[int, int]] = []
    for i in range(n):
        for j in range(i + 1, n):
            score = matrix[i][j]
            if score >= threshold:
                union(i, j)
            if score >= duplicate_threshold:
                duplicates.append((i, j))
    groups: dict[int, list[int]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    return [sorted(group) for group in groups.values()], duplicates
