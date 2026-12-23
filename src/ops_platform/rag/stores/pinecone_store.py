"""Pinecone Serverless (cliente asíncrono oficial)."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence

from pinecone import PineconeAsyncio, ServerlessSpec
from pinecone.exceptions import NotFoundException

from ops_platform.errors import ConfigurationError
from ops_platform.rag.models import Chunk, ScoredChunk
from ops_platform.rag.stores.base import Where

READY_TIMEOUT_SECONDS = 120


class PineconeStore:
    name = "pinecone"

    def __init__(
        self,
        *,
        api_key: str,
        index_name: str,
        namespace: str,
        cloud: str,
        region: str,
        batch_size: int = 100,
    ):
        self.index_name, self.namespace = index_name, namespace
        self.cloud, self.region, self.batch_size = cloud, region, batch_size
        self._api_key = api_key
        self._pc: PineconeAsyncio | None = None
        self._index = None

    async def ensure_ready(self, dimension: int) -> None:
        if self._index is not None:
            return
        pc = PineconeAsyncio(api_key=self._api_key)
        try:
            if not await pc.has_index(self.index_name):
                await pc.create_index(
                    name=self.index_name,
                    dimension=dimension,
                    metric="cosine",
                    spec=ServerlessSpec(cloud=self.cloud, region=self.region),
                )
            description = await self._wait_until_ready(pc)
            if description.dimension != dimension:
                raise ConfigurationError(
                    f"El índice '{self.index_name}' tiene dimensión {description.dimension} y los "
                    f"embeddings tienen {dimension}. Usa otro PINECONE_INDEX_NAME o bórralo."
                )
            self._index = pc.IndexAsyncio(host=description.host)
            self._pc = pc
        except BaseException:
            await pc.close()
            raise

    async def _wait_until_ready(self, pc: PineconeAsyncio):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + READY_TIMEOUT_SECONDS
        while True:
            description = await pc.describe_index(self.index_name)
            status = description.status
            ready = (
                status.get("ready") if isinstance(status, dict) else getattr(status, "ready", False)
            )
            if ready:
                return description
            if loop.time() > deadline:
                raise TimeoutError(f"El índice '{self.index_name}' no estuvo listo a tiempo")
            await asyncio.sleep(2)

    def _require_index(self):
        if self._index is None:
            raise RuntimeError("Llamar a ensure_ready() antes de usar el almacén")
        return self._index

    async def reset(self) -> None:
        try:
            await self._require_index().delete(delete_all=True, namespace=self.namespace)
        except NotFoundException:  # primer uso: el namespace aún no existe
            pass

    async def upsert(self, chunks: Sequence[Chunk], vectors: Sequence[Sequence[float]]) -> None:
        index = self._require_index()
        records = [
            {"id": c.id, "values": list(v), "metadata": {**c.metadata, "text": c.text}}
            for c, v in zip(chunks, vectors, strict=True)
        ]
        for start in range(0, len(records), self.batch_size):
            await index.upsert(
                vectors=records[start : start + self.batch_size], namespace=self.namespace
            )

    async def count(self) -> int:
        stats = await self._require_index().describe_index_stats()
        namespaces = stats.namespaces or {}
        entry = namespaces.get(self.namespace)
        return int(entry.vector_count) if entry else 0

    async def query(
        self, vector: Sequence[float], top_k: int, where: Where | None = None
    ) -> list[ScoredChunk]:
        response = await self._require_index().query(
            vector=list(vector),
            top_k=top_k,
            namespace=self.namespace,
            filter=where or None,
            include_metadata=True,
        )
        results = []
        for match in response.matches:
            metadata = dict(match.metadata or {})
            text = str(metadata.pop("text", ""))
            results.append(
                ScoredChunk(
                    id=match.id, text=text, metadata=metadata, score=match.score, backend=self.name
                )
            )
        return results

    async def aclose(self) -> None:
        if self._index is not None:
            await self._index.close()
            self._index = None
        if self._pc is not None:
            await self._pc.close()
            self._pc = None
