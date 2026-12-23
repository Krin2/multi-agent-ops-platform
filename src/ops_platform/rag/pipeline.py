"""Pipeline de ingesta: carga → chunking → embeddings → escritura en todos los almacenes.

Los embeddings se calculan una sola vez y se escriben en cada almacén configurado (Pinecone y
Chroma en el modo por defecto), de modo que el respaldo siempre tiene los mismos datos. Cada
almacén se escribe de forma independiente: si uno falla, el otro se completa y el manifiesto
deja constancia del estado de cada uno. Los ids de los chunks son deterministas y el manifiesto
guarda un hash del contenido, así que reingestar sin cambios no hace nada.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

from ops_platform.errors import ConfigurationError, OpsPlatformError, ProviderUnavailableError
from ops_platform.rag.chunk_store import ChunkStore, Manifest, StoreStatus
from ops_platform.rag.chunking import chunk_documents
from ops_platform.rag.embeddings import Embedder, OpenAIEmbedder
from ops_platform.rag.loaders import Loader, default_loader
from ops_platform.rag.models import Chunk
from ops_platform.rag.stores import VectorStore, build_stores
from ops_platform.retry import retry_async
from ops_platform.settings import Settings

logger = logging.getLogger(__name__)


class IngestError(OpsPlatformError):
    code = "ingest_failed"


class IngestReport(BaseModel):
    version: str
    documents: int
    chunks: int
    skipped: bool = False  # el corpus no cambió y todos los almacenes estaban al día
    stores: dict[str, StoreStatus]


def corpus_version(chunks: Sequence[Chunk], embedding_model: str) -> str:
    """Hash estable del contenido, de la metadata y del modelo de embeddings."""
    digest = hashlib.sha256(embedding_model.encode())
    for chunk in sorted(chunks, key=lambda c: c.id):
        digest.update(chunk.model_dump_json().encode())
    return digest.hexdigest()[:16]


class IngestPipeline:
    def __init__(
        self,
        loader: Loader,
        embedder: Embedder,
        stores: Sequence[VectorStore],
        chunk_store: ChunkStore,
        *,
        chunk_size: int = 600,
        chunk_overlap: int = 80,
        min_chunk_tokens: int = 200,
        max_chunk_tokens: int = 800,
        attempts: int = 3,
        base_delay: float = 0.5,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        if not stores:
            raise ValueError("Se necesita al menos un almacén vectorial.")
        self.loader, self.embedder = loader, embedder
        self.stores, self.chunk_store = list(stores), chunk_store
        self.chunking = {
            "chunk_size": chunk_size,
            "chunk_overlap": chunk_overlap,
            "min_tokens": min_chunk_tokens,
            "max_tokens": max_chunk_tokens,
        }
        self.attempts, self.base_delay, self._sleep = attempts, base_delay, sleep

    @classmethod
    def from_settings(cls, settings: Settings) -> IngestPipeline:
        return cls(
            default_loader(Path(settings.knowledge_dir)),
            OpenAIEmbedder.from_settings(settings),
            build_stores(settings),
            ChunkStore(settings.index_dir),
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
            min_chunk_tokens=settings.min_chunk_tokens,
            max_chunk_tokens=settings.max_chunk_tokens,
            attempts=settings.vector_max_attempts,
        )

    async def _retry[T](self, operation: Callable[[], Awaitable[T]], label: str) -> T:
        return await retry_async(
            operation,
            attempts=self.attempts,
            retry_on=(Exception,),
            fatal=(ConfigurationError,),  # un reintento no arregla una configuración errónea
            base_delay=self.base_delay,
            sleep=self._sleep,
            label=label,
        )

    async def _write_store(
        self, store: VectorStore, chunks: list[Chunk], vectors: list[list[float]]
    ) -> StoreStatus:
        try:
            await self._retry(
                lambda: store.ensure_ready(len(vectors[0])), f"{store.name}: preparar"
            )
            await self._retry(store.reset, f"{store.name}: vaciar")
            await self._retry(lambda: store.upsert(chunks, vectors), f"{store.name}: escribir")
            logger.info("Almacén %s actualizado", store.name, extra={"chunks": len(chunks)})
            return StoreStatus(ok=True, count=len(chunks))
        except Exception as error:  # un almacén caído no debe impedir completar el otro
            logger.error("No se pudo escribir en %s", store.name, extra={"error": str(error)})
            return StoreStatus(ok=False, error=f"{type(error).__name__}: {error}")

    async def run(self, *, force: bool = False) -> IngestReport:
        docs = await asyncio.to_thread(self.loader.load)
        if not docs:
            raise IngestError("No hay documentos para indexar en la carpeta de conocimiento.")
        chunks = await asyncio.to_thread(lambda: chunk_documents(docs, **self.chunking))
        version = corpus_version(chunks, self.embedder.model)

        previous = await self.chunk_store.read_manifest()
        names = {s.name for s in self.stores}
        if (
            not force
            and previous is not None
            and previous.version == version
            and set(previous.stores) == names
            and all(s.ok for s in previous.stores.values())
        ):
            logger.info("Corpus sin cambios; nada que indexar", extra={"version": version})
            return IngestReport(
                version=version,
                documents=len(docs),
                chunks=len(chunks),
                skipped=True,
                stores=previous.stores,
            )

        vectors = await self.embedder.embed_documents([c.text for c in chunks])
        results = await asyncio.gather(
            *(self._write_store(s, chunks, vectors) for s in self.stores)
        )
        statuses = {s.name: result for s, result in zip(self.stores, results, strict=True)}

        manifest = Manifest(
            version=version,
            embedding_model=self.embedder.model,
            dimension=len(vectors[0]),
            chunk_count=len(chunks),
            created_at=datetime.now(UTC),
            stores=statuses,
        )
        # Los chunks locales se guardan siempre: alimentan la recuperación léxica de respaldo.
        await self.chunk_store.write(chunks, manifest)

        if not any(s.ok for s in statuses.values()):
            detail = "; ".join(f"{n}: {s.error}" for n, s in statuses.items())
            raise ProviderUnavailableError(f"No se pudo escribir en ningún almacén. {detail}")
        return IngestReport(
            version=version, documents=len(docs), chunks=len(chunks), stores=statuses
        )

    async def aclose(self) -> None:
        await asyncio.gather(*(s.aclose() for s in self.stores))
