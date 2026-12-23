"""Búsqueda vectorial resistente a fallos.

Cada almacén se intenta hasta `VECTOR_MAX_ATTEMPTS` veces con espera creciente; si no responde,
se pasa al siguiente (Pinecone → Chroma). Un almacén caído se omite durante un tiempo para no
pagar los reintentos en cada consulta. Si fallan los embeddings de la consulta no hay nada que
buscar: se lanza `ProviderUnavailableError` y el recuperador degrada a búsqueda léxica.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Sequence

from ops_platform.errors import ConfigurationError, ProviderUnavailableError
from ops_platform.rag.embeddings import Embedder
from ops_platform.rag.models import VectorResult
from ops_platform.rag.stores import VectorStore, Where
from ops_platform.retry import retry_async

logger = logging.getLogger(__name__)


class ResilientVectorSearch:
    def __init__(
        self,
        embedder: Embedder,
        stores: Sequence[VectorStore],
        *,
        attempts: int = 3,
        base_delay: float = 0.5,
        cooldown: float = 30.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        if not stores:
            raise ValueError("Se necesita al menos un almacén vectorial.")
        self.embedder, self.stores = embedder, list(stores)
        self.attempts, self.base_delay, self.cooldown = attempts, base_delay, cooldown
        self._sleep, self._clock = sleep, clock
        self._ready: set[str] = set()
        self._down_until: dict[str, float] = {}

    async def _query_store(
        self, store: VectorStore, vector: list[float], top_k: int, where: Where | None
    ):
        async def operation():
            if store.name not in self._ready:
                await store.ensure_ready(len(vector))
                self._ready.add(store.name)
            return await store.query(vector, top_k, where)

        return await retry_async(
            operation,
            attempts=self.attempts,
            retry_on=(Exception,),
            fatal=(ConfigurationError,),
            base_delay=self.base_delay,
            sleep=self._sleep,
            label=f"{store.name}: consulta",
        )

    async def search(self, query: str, top_k: int, where: Where | None = None) -> VectorResult:
        vector = await self.embedder.embed_query(query)  # ProviderUnavailableError si falla
        notes: list[str] = []
        for index, store in enumerate(self.stores):
            if self._down_until.get(store.name, 0.0) > self._clock():
                notes.append(f"{store.name}: omitido (caído hace poco)")
                continue
            try:
                chunks = await self._query_store(store, vector, top_k, where)
            except Exception as error:
                self._down_until[store.name] = self._clock() + self.cooldown
                self._ready.discard(store.name)  # al volver, se vuelve a preparar
                notes.append(f"{store.name}: {type(error).__name__}")
                logger.warning(
                    "Almacén vectorial sin respuesta",
                    extra={"store": store.name, "error": type(error).__name__},
                )
                continue
            used_fallback = index > 0
            if used_fallback:
                logger.warning("Consulta atendida por el respaldo", extra={"store": store.name})
            return VectorResult(
                chunks=chunks, backend=store.name, degraded=used_fallback, notes=notes
            )
        raise ProviderUnavailableError("Ningún almacén vectorial respondió: " + "; ".join(notes))

    async def aclose(self) -> None:
        await asyncio.gather(*(s.aclose() for s in self.stores))
