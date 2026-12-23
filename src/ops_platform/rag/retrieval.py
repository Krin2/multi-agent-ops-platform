"""Recuperación híbrida: BM25 + búsqueda vectorial, fusión por rango y rerank opcional."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from typing import Literal, Protocol

from pydantic import BaseModel, Field

from ops_platform.rag.chunk_store import ChunkStore
from ops_platform.rag.embeddings import Embedder, OpenAIEmbedder
from ops_platform.rag.lexical import LexicalSearch
from ops_platform.rag.models import ScoredChunk
from ops_platform.rag.rerank import PineconeReranker, Reranker
from ops_platform.rag.stores import VectorStore, Where, build_stores
from ops_platform.settings import Settings

logger = logging.getLogger(__name__)

Mode = Literal["hybrid", "vector", "lexical"]
RRF_K = 60  # constante habitual de la fusión por rango recíproco


class SearchResult(BaseModel):
    query: str
    mode: Mode
    chunks: list[ScoredChunk]
    reranked: bool = False
    degraded: bool = False
    notes: list[str] = Field(default_factory=list)


class VectorSearch(Protocol):
    async def search(
        self, query: str, top_k: int, where: Where | None = None
    ) -> list[ScoredChunk]: ...

    async def aclose(self) -> None: ...


class StoreVectorSearch:
    """Embebe la consulta y busca en un almacén vectorial."""

    def __init__(self, embedder: Embedder, store: VectorStore):
        self.embedder, self.store = embedder, store
        self._ready = False

    async def search(self, query: str, top_k: int, where: Where | None = None) -> list[ScoredChunk]:
        vector = await self.embedder.embed_query(query)
        if not self._ready:
            await self.store.ensure_ready(len(vector))
            self._ready = True
        return await self.store.query(vector, top_k, where)

    async def aclose(self) -> None:
        await self.store.aclose()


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
        store = build_stores(settings)[
            0
        ]  # el principal; el respaldo llega con la rama de resiliencia
        reranker = PineconeReranker.from_settings(settings) if settings.rerank_enabled else None
        return cls(
            StoreVectorSearch(OpenAIEmbedder.from_settings(settings), store),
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
        vector_task = (
            self.vector.search(query, fetch, where) if mode in ("hybrid", "vector") else None
        )
        lexical_task = (
            self.lexical.search(query, fetch, where) if mode in ("hybrid", "lexical") else None
        )
        vector_hits, lexical_hits = await asyncio.gather(
            vector_task or _empty(), lexical_task or _empty()
        )

        if mode == "vector":
            ranked = vector_hits
        elif mode == "lexical":
            ranked = lexical_hits
        else:
            ranked = reciprocal_rank_fusion(
                [(self.vector_weight, vector_hits), (self.lexical_weight, lexical_hits)]
            )

        result = SearchResult(query=query, mode=mode, chunks=ranked[:top_k])
        use_rerank = self.reranker is not None and rerank is not False and mode == "hybrid"
        if use_rerank:
            await self._apply_rerank(result, ranked)
        return result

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
