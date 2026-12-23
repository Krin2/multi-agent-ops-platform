"""Recuperación híbrida: BM25 + búsqueda vectorial, fusión por rango y rerank opcional."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from typing import Literal, Protocol

from pydantic import BaseModel, Field

from ops_platform.errors import ProviderUnavailableError
from ops_platform.rag.chunk_store import ChunkStore
from ops_platform.rag.embeddings import OpenAIEmbedder
from ops_platform.rag.lexical import LexicalSearch
from ops_platform.rag.models import ScoredChunk, VectorResult
from ops_platform.rag.rerank import PineconeReranker, Reranker
from ops_platform.rag.resilience import ResilientVectorSearch
from ops_platform.rag.stores import Where, build_stores
from ops_platform.settings import Settings

logger = logging.getLogger(__name__)

Mode = Literal["hybrid", "vector", "lexical"]
RRF_K = 60  # constante habitual de la fusión por rango recíproco


class SearchResult(BaseModel):
    query: str
    mode: Mode
    chunks: list[ScoredChunk]
    vector_backend: str | None = None  # almacén que atendió la rama vectorial
    reranked: bool = False
    degraded: bool = False
    notes: list[str] = Field(default_factory=list)


class VectorSearch(Protocol):
    async def search(self, query: str, top_k: int, where: Where | None = None) -> VectorResult: ...

    async def aclose(self) -> None: ...


def reciprocal_rank_fusion(
    rankings: Sequence[tuple[float, Sequence[ScoredChunk]]], k: int = RRF_K
) -> list[ScoredChunk]:
    """Combina rankings sin comparar sus puntuaciones (BM25 y similitud no son comparables).

    Cada chunk suma `peso / (k + posición)` por cada ranking donde aparece.
    """
    fused: dict[str, float] = {}
    by_id: dict[str, ScoredChunk] = {}
    for weight, ranking in rankings:
        for position, chunk in enumerate(ranking, start=1):
            fused[chunk.id] = fused.get(chunk.id, 0.0) + weight / (k + position)
            by_id.setdefault(chunk.id, chunk)
    return [
        by_id[chunk_id].model_copy(update={"score": score, "backend": "hybrid"})
        for chunk_id, score in sorted(fused.items(), key=lambda item: -item[1])
    ]


class HybridRetriever:
    def __init__(
        self,
        vector: VectorSearch,
        lexical: LexicalSearch,
        reranker: Reranker | None = None,
        *,
        top_k: int = 4,
        candidates: int = 20,
        vector_weight: float = 1.0,
        lexical_weight: float = 1.0,
        rerank_candidates: int = 10,
    ):
        self.vector, self.lexical, self.reranker = vector, lexical, reranker
        self.top_k, self.candidates = top_k, candidates
        self.vector_weight, self.lexical_weight = vector_weight, lexical_weight
        self.rerank_candidates = rerank_candidates

    @classmethod
    def from_settings(cls, settings: Settings) -> HybridRetriever:
        reranker = PineconeReranker.from_settings(settings) if settings.rerank_enabled else None
        return cls(
            ResilientVectorSearch(
                OpenAIEmbedder.from_settings(settings),
                build_stores(settings),
                attempts=settings.vector_max_attempts,
            ),
            LexicalSearch(ChunkStore(settings.index_dir)),
            reranker,
            top_k=settings.retrieval_top_k,
            candidates=settings.retrieval_candidates,
            vector_weight=settings.hybrid_vector_weight,
            lexical_weight=settings.hybrid_lexical_weight,
            rerank_candidates=settings.rerank_candidates,
        )

    async def search(
        self,
        query: str,
        *,
        top_k: int | None = None,
        where: Where | None = None,
        mode: Mode = "hybrid",
        rerank: bool | None = None,
    ) -> SearchResult:
        """`rerank=None` aplica el reranker si está configurado; `False` lo omite."""
        top_k = top_k or self.top_k
        fetch = max(self.candidates, top_k)
        want_vector, want_lexical = mode in ("hybrid", "vector"), mode in ("hybrid", "lexical")
        vector_outcome, lexical_hits = await asyncio.gather(
            self._vector(query, fetch, where) if want_vector else _none(),
            self.lexical.search(query, fetch, where) if want_lexical else _empty(),
        )

        notes: list[str] = []
        degraded = False
        vector_backend = None
        vector_hits: list[ScoredChunk] = []
        if isinstance(vector_outcome, VectorResult):
            vector_hits, vector_backend = vector_outcome.chunks, vector_outcome.backend
            degraded, notes = vector_outcome.degraded, list(vector_outcome.notes)
        elif isinstance(vector_outcome, ProviderUnavailableError):
            if mode == "vector":
                raise vector_outcome
            # Sin vectores (embeddings o almacenes caídos) la búsqueda léxica sigue respondiendo.
            degraded = True
            notes = [f"vector_unavailable: {vector_outcome}"]
            logger.warning("Rama vectorial no disponible; se usa solo BM25")

        if mode == "vector":
            ranked = vector_hits
        elif mode == "lexical" or (degraded and not vector_hits):
            ranked = lexical_hits
        else:
            ranked = reciprocal_rank_fusion(
                [(self.vector_weight, vector_hits), (self.lexical_weight, lexical_hits)]
            )

        result = SearchResult(
            query=query,
            mode=mode,
            chunks=ranked[:top_k],
            vector_backend=vector_backend,
            degraded=degraded,
            notes=notes,
        )
        use_rerank = self.reranker is not None and rerank is not False and mode == "hybrid"
        if use_rerank:
            await self._apply_rerank(result, ranked)
        return result

    async def _vector(self, query: str, top_k: int, where: Where | None):
        """El resultado de la rama vectorial, o el `ProviderUnavailableError` si no hubo ninguno."""
        try:
            return await self.vector.search(query, top_k, where)
        except ProviderUnavailableError as error:
            return error

    async def _apply_rerank(self, result: SearchResult, ranked: list[ScoredChunk]) -> None:
        assert self.reranker is not None
        pool = ranked[: max(self.rerank_candidates, len(result.chunks))]
        try:
            result.chunks = await self.reranker.rerank(result.query, pool, len(result.chunks))
            result.reranked = True
        except Exception as error:  # el rerank mejora el orden, pero no es imprescindible
            logger.warning("Rerank omitido", extra={"error": type(error).__name__})
            result.degraded = True
            result.notes.append(f"rerank_unavailable: {error}")

    async def aclose(self) -> None:
        await self.vector.aclose()
        if self.reranker is not None:
            await self.reranker.aclose()


async def _empty() -> list[ScoredChunk]:
    return []


async def _none() -> None:
    return None
