"""Chroma como servidor (cliente asíncrono HTTP).

Chroma no admite listas en la metadata: se guardan unidas con `|` y se restauran al leer
(las claves afectadas quedan registradas en `_lists`).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import chromadb

from ops_platform.rag.models import Chunk, MetaValue, ScoredChunk
from ops_platform.rag.stores.base import Where

LIST_SEPARATOR = "|"
LISTS_KEY = "_lists"


def encode_metadata(metadata: dict[str, MetaValue]) -> dict[str, str | int | float | bool]:
    encoded: dict[str, str | int | float | bool] = {}
    list_keys = []
    for key, value in metadata.items():
        if isinstance(value, list):
            encoded[key] = LIST_SEPARATOR.join(value)
            list_keys.append(key)
        else:
            encoded[key] = value
    if list_keys:
        encoded[LISTS_KEY] = LIST_SEPARATOR.join(list_keys)
    return encoded


def decode_metadata(raw: dict[str, Any] | None) -> dict[str, MetaValue]:
    metadata = dict(raw or {})
    for key in str(metadata.pop(LISTS_KEY, "")).split(LIST_SEPARATOR):
        if key in metadata:
            value = str(metadata[key])
            metadata[key] = value.split(LIST_SEPARATOR) if value else []
    return metadata


def to_chroma_where(where: Where | None) -> dict[str, Any] | None:
    """Chroma exige `$and` para combinar varias condiciones de igualdad."""
    if not where:
        return None
    if len(where) == 1:
        return dict(where)
    return {"$and": [{k: v} for k, v in where.items()]}


class ChromaStore:
    name = "chroma"

    def __init__(self, *, host: str, port: int, collection: str, batch_size: int = 100):
        self.host, self.port, self.collection_name = host, port, collection
        self.batch_size = batch_size
        self._client = None
        self._collection = None

    async def _get_collection(self):
        assert self._client is not None
        return await self._client.get_or_create_collection(
            name=self.collection_name, configuration={"hnsw": {"space": "cosine"}}
        )

    async def ensure_ready(self, dimension: int) -> None:
        if self._collection is not None:
            return
        self._client = await chromadb.AsyncHttpClient(host=self.host, port=self.port)
        self._collection = await self._get_collection()

    def _require(self):
        if self._collection is None:
            raise RuntimeError("Llamar a ensure_ready() antes de usar el almacén")
        return self._collection

    async def reset(self) -> None:
        self._require()
        assert self._client is not None
        await self._client.delete_collection(self.collection_name)
        self._collection = await self._get_collection()

    async def upsert(self, chunks: Sequence[Chunk], vectors: Sequence[Sequence[float]]) -> None:
        collection = self._require()
        for start in range(0, len(chunks), self.batch_size):
            part = slice(start, start + self.batch_size)
            await collection.upsert(
                ids=[c.id for c in chunks[part]],
                embeddings=[list(v) for v in vectors[part]],
                documents=[c.text for c in chunks[part]],
                metadatas=[encode_metadata(c.metadata) for c in chunks[part]],
            )

    async def count(self) -> int:
        return await self._require().count()

    async def query(
        self, vector: Sequence[float], top_k: int, where: Where | None = None
    ) -> list[ScoredChunk]:
        result = await self._require().query(
            query_embeddings=[list(vector)],
            n_results=top_k,
            where=to_chroma_where(where),
            include=["documents", "metadatas", "distances"],
        )
        ids, docs = result["ids"][0], result["documents"][0]
        metas, distances = result["metadatas"][0], result["distances"][0]
        return [
            ScoredChunk(
                id=chunk_id,
                text=doc or "",
                metadata=decode_metadata(meta),
                score=1.0 - distance,  # distancia coseno -> similitud
                backend=self.name,
            )
            for chunk_id, doc, meta, distance in zip(ids, docs, metas, distances, strict=True)
        ]

    async def aclose(self) -> None:
        self._collection = None
        self._client = None
