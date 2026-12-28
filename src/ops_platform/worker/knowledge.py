"""Reindexado de la base de conocimiento desde el worker."""

from __future__ import annotations

from ops_platform.infra import KnowledgeStatus
from ops_platform.rag.chunk_store import ChunkStore
from ops_platform.rag.pipeline import IngestPipeline
from ops_platform.settings import Settings


def make_reindexer(settings: Settings):
    """Devuelve `async (force) -> KnowledgeStatus` que corre la ingesta completa."""

    async def reindex(force: bool) -> KnowledgeStatus:
        pipeline = IngestPipeline.from_settings(settings)
        try:
            report = await pipeline.run(force=force)
        finally:
            await pipeline.aclose()
        manifest = await ChunkStore(settings.index_dir).read_manifest()
        return KnowledgeStatus(
            version=report.version,
            documents=report.documents,
            chunks=report.chunks,
            embedding_model=manifest.embedding_model if manifest else None,
            stores={name: s.model_dump() for name, s in report.stores.items()},
        )

    return reindex


async def current_status(settings: Settings) -> KnowledgeStatus:
    """Estado según el manifiesto local (al arrancar el worker, antes de cualquier reindexado)."""
    manifest = await ChunkStore(settings.index_dir).read_manifest()
    if manifest is None:
        return KnowledgeStatus()
    chunks = await ChunkStore(settings.index_dir).read_chunks()
    return KnowledgeStatus(
        version=manifest.version,
        documents=len({c.metadata.get("doc_id", c.id) for c in chunks}),
        chunks=manifest.chunk_count,
        embedding_model=manifest.embedding_model,
        stores={name: s.model_dump() for name, s in manifest.stores.items()},
    )
