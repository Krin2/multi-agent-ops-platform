"""Reordenamiento de candidatos con el servicio de inferencia de Pinecone.

El plan gratuito tiene cuota limitada, por eso el rerank es opcional (`RERANK_ENABLED`) y el
recuperador sigue funcionando sin él: si falla o se agota la cuota, conserva el orden de la
fusión y lo indica en el resultado.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import Protocol

from pinecone import PineconeAsyncio

from ops_platform.errors import OpsPlatformError
from ops_platform.rag.models import ScoredChunk
from ops_platform.retry import retry_async
from ops_platform.settings import Settings


class RerankUnavailableError(OpsPlatformError):
    code = "rerank_unavailable"


class Reranker(Protocol):
    async def rerank(
        self, query: str, chunks: Sequence[ScoredChunk], top_n: int
    ) -> list[ScoredChunk]: ...

    async def aclose(self) -> None: ...


def is_quota_error(error: Exception) -> bool:
    """Una cuota agotada no mejora reintentando."""
    text = str(error).lower()
    return getattr(error, "status", None) == 429 and ("month" in text or "limit for the" in text)


class PineconeReranker:
    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        attempts: int = 3,
        max_requests: int | None = None,
        base_delay: float = 1.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self.model, self.attempts, self.max_requests = model, attempts, max_requests
        self.base_delay, self._sleep = base_delay, sleep
        self.requests = 0  # solicitudes reales (consumen cuota)
        self._api_key = api_key
        self._pc: PineconeAsyncio | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> PineconeReranker:
        settings.require("pinecone_api_key", "rerank_model")
        return cls(
            settings.pinecone_api_key.get_secret_value(),
            settings.rerank_model,
            attempts=settings.vector_max_attempts,
        )

    async def _request(self, query: str, chunks: Sequence[ScoredChunk], top_n: int):
        if self._pc is None:
            self._pc = PineconeAsyncio(api_key=self._api_key)
        self.requests += 1
        return await self._pc.inference.rerank(
            model=self.model,
            query=query,
            documents=[{"id": c.id, "text": c.text} for c in chunks],
            rank_fields=["text"],
            return_documents=False,
            top_n=min(top_n, len(chunks)),
            parameters={"truncate": "END"},
        )

    async def rerank(
        self, query: str, chunks: Sequence[ScoredChunk], top_n: int
    ) -> list[ScoredChunk]:
        if not chunks:
            return []
        if self.max_requests is not None and self.requests >= self.max_requests:
            raise RerankUnavailableError(
                f"Tope de {self.max_requests} solicitudes de rerank alcanzado"
            )
        try:
            result = await retry_async(
                lambda: self._request(query, chunks, top_n),
                attempts=self.attempts,
                retry_on=(Exception,),
                base_delay=self.base_delay,
                sleep=self._sleep,
                label="rerank",
            )
        except Exception as error:
            kind = "cuota agotada" if is_quota_error(error) else type(error).__name__
            raise RerankUnavailableError(f"Rerank no disponible ({kind})") from error
        ordered = sorted(result.data, key=lambda item: -item.score)
        return [
            chunks[item.index].model_copy(update={"score": float(item.score), "backend": "rerank"})
            for item in ordered[:top_n]
        ]

    async def aclose(self) -> None:
        if self._pc is not None:
            await self._pc.close()
            self._pc = None
