"""Contrato común de las bases vectoriales."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from ops_platform.rag.models import Chunk, ScoredChunk

# Filtro de igualdad sobre la metadata, p. ej. {"category": "ficha", "product": "Cafetera Aroma X"}.
# Es el subconjunto común a Pinecone y Chroma.
Where = dict[str, str | int | float | bool]


class VectorStore(Protocol):
    name: str

    async def ensure_ready(self, dimension: int) -> None:
        """Crea el índice o la colección si no existe y comprueba la dimensión."""

    async def reset(self) -> None:
        """Borra todos los vectores del espacio de trabajo (la ingesta reconstruye de cero)."""

    async def upsert(self, chunks: Sequence[Chunk], vectors: Sequence[Sequence[float]]) -> None: ...

    async def count(self) -> int: ...

    async def query(
        self, vector: Sequence[float], top_k: int, where: Where | None = None
    ) -> list[ScoredChunk]:
        """Los más cercanos al vector, con `score` de similitud (mayor es mejor)."""

    async def aclose(self) -> None: ...
