"""Similarity backends for the Proximity agent (research.md R8).

Two backends, chosen by the capability check: embeddings from a configured embedding profile, and
TF-IDF as the dependency-free default. The model names the resulting clusters; it does not decide
which hypotheses belong together.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Protocol

from co_scientist.models.hypothesis import Hypothesis
from co_scientist.providers.base import ModelProvider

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


class TfidfSimilarity:
    """Lexical similarity. The default backend and the one tests use."""

    name = "tf-idf"

    async def similarities(self, hypotheses: Sequence[Hypothesis]) -> list[list[float]]:
        if not hypotheses:
            return []
        from sklearn.feature_extraction.text import TfidfVectorizer

        texts = [_text(h) for h in hypotheses]
        try:
            matrix = TfidfVectorizer(stop_words="english").fit_transform(texts)
        except ValueError:
            # Every term was a stop word; fall back to raw terms.
            matrix = TfidfVectorizer().fit_transform(texts)
        vectors = matrix.toarray().tolist()
        return [[cosine(a, b) for b in vectors] for a in vectors]


class EmbeddingSimilarity:
    """Cosine similarity over embeddings from a configured embedding profile."""

    name = "embeddings"

    def __init__(self, provider: ModelProvider) -> None:
        self.provider = provider

    async def similarities(self, hypotheses: Sequence[Hypothesis]) -> list[list[float]]:
        if not hypotheses:
            return []
        vectors = await self.provider.embed([_text(h) for h in hypotheses])
        return [[cosine(a, b) for b in vectors] for a in vectors]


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
