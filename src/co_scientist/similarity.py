"""Similarity backends for the Proximity agent (research.md R8).

Three backends, chosen by the capability check: embeddings from a configured embedding profile,
model-judged pairwise scoring for small pools, and TF-IDF as the dependency-free default. Only the
embedding and model-judged backends cost model calls; which one a run uses is `agents.similarity`.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Sequence
from typing import Protocol

from pydantic import BaseModel, Field

from co_scientist.models.hypothesis import Hypothesis
from co_scientist.providers.base import ProviderError
from co_scientist.providers.registry import InvalidOutputError, StructuredResult

# The model judges every pair, so the call grows with the square of the pool. Above this many
# hypotheses the model-judged backend hands over to its fallback instead of writing a huge prompt.
MAX_JUDGED_POOL = 16

# Cosine similarity at or above this threshold puts two hypotheses in one cluster.
CLUSTER_THRESHOLD = 0.55
# At or above this, they are near-duplicates.
DUPLICATE_THRESHOLD = 0.85


class SimilarityBackend(Protocol):
    name: str

    async def similarities(self, hypotheses: Sequence[Hypothesis]) -> list[list[float]]:
        """A symmetric matrix of pairwise similarities in [0, 1], 1.0 on the diagonal."""


class StructuredCaller(Protocol):
    """The part of `AgentLLM` this module needs: one structured call, recorded and metered."""

    async def structured(
        self, system: str, user: str, schema: type[PairScores]
    ) -> StructuredResult[PairScores]: ...


class PairScore(BaseModel):
    pair: int
    score: float = Field(ge=0.0, le=1.0)


class PairScores(BaseModel):
    scores: list[PairScore] = Field(default_factory=list)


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


class ModelJudgedSimilarity:
    """Pairwise similarity judged by the Proximity agent's own model.

    Lexical overlap is a poor proxy for whether two hypotheses propose the same mechanism, and not
    every deployment has an embedding endpoint. This backend asks the model instead, scoring every
    pair in one structured call so the cost is one call per clustering, not one per pair.

    The model judges; it never decides the groups. The scores go through the same agglomerative
    clustering as every other backend, so a model that returns nonsense cannot invent a grouping
    that the thresholds would not produce.

    It falls back to `fallback` — TF-IDF unless told otherwise — for a pool too large to judge in
    one prompt, and for any model failure, because clustering is on the path of every iteration and
    must not take a run down with it. `name` reports what was actually used.
    """

    def __init__(
        self,
        llm: StructuredCaller,
        goal: str,
        fallback: SimilarityBackend | None = None,
        max_pool: int = MAX_JUDGED_POOL,
    ) -> None:
        self.llm = llm
        self.goal = goal
        self.fallback: SimilarityBackend = fallback or TfidfSimilarity()
        self.max_pool = max_pool
        self.name = "model-judged"
        self.notes: list[str] = []

    def _identity(self, n: int) -> list[list[float]]:
        return [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]

    async def _delegate(self, hypotheses: Sequence[Hypothesis], why: str) -> list[list[float]]:
        self.name = self.fallback.name
        self.notes.append(f"model-judged similarity gave way to {self.fallback.name}: {why}")
        return await self.fallback.similarities(hypotheses)

    async def similarities(self, hypotheses: Sequence[Hypothesis]) -> list[list[float]]:
        if not hypotheses:
            return []
        n = len(hypotheses)
        if n > self.max_pool:
            return await self._delegate(
                hypotheses, f"{n} hypotheses is more than the {self.max_pool} it judges in one call"
            )

        pairs = [(i, j) for i in range(n) for j in range(i + 1, n)]
        listed = "\n\n".join(
            f"[{i}] {h.title or h.summary[:120]}\n{h.summary}" for i, h in enumerate(hypotheses)
        )
        asked = "\n".join(f"{k}: [{i}] vs [{j}]" for k, (i, j) in enumerate(pairs))
        # Imported here: `agents.base` reads this module, so importing it at module scope cycles.
        from co_scientist.agents.base import load_prompt

        prompt = load_prompt("proximity_similarity")
        try:
            result = await self.llm.structured(
                prompt.render(goal=self.goal, hypotheses=listed, pairs=asked),
                "Score every pair now.",
                PairScores,
            )
        except (InvalidOutputError, ProviderError) as exc:
            return await self._delegate(hypotheses, str(exc))

        scored = {entry.pair: entry.score for entry in result.value.scores}
        missing = [k for k in range(len(pairs)) if k not in scored]
        if missing:
            # A partial answer would silently read as "those pairs are unrelated", which would let
            # near-duplicates through; the fallback scores every pair.
            return await self._delegate(
                hypotheses, f"{len(missing)} of {len(pairs)} pairs were not scored"
            )
        matrix = self._identity(n)
        for k, (i, j) in enumerate(pairs):
            matrix[i][j] = matrix[j][i] = scored[k]
        return matrix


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
