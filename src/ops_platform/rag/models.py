"""Modelos de datos del RAG."""

from __future__ import annotations

from pydantic import BaseModel, Field

# Tipos que aceptan como metadata las bases vectoriales: escalares o listas de texto.
MetaValue = str | int | float | bool | list[str]


class Chunk(BaseModel):
    """Fragmento de un documento, listo para indexar.

    `id` es determinista (`<doc_id>#<posición>`): reingestar el mismo contenido es idempotente.
    """

    id: str
    text: str
    metadata: dict[str, MetaValue] = Field(default_factory=dict)

    @property
    def source(self) -> str:
        return str(self.metadata.get("source", ""))


class ScoredChunk(Chunk):
    """Resultado de una búsqueda. `score` es comparable solo dentro del mismo backend."""

    score: float
    backend: str = ""


class VectorResult(BaseModel):
    """Resultado de la rama vectorial: los chunks, qué almacén respondió y qué se degradó."""

    chunks: list[ScoredChunk]
    backend: str
    degraded: bool = False
    notes: list[str] = Field(default_factory=list)
