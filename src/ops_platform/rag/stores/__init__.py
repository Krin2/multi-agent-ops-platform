"""Bases vectoriales y su construcción según `VECTOR_BACKEND`."""

from ops_platform.rag.stores.base import VectorStore, Where
from ops_platform.rag.stores.chroma_store import ChromaStore
from ops_platform.rag.stores.pinecone_store import PineconeStore
from ops_platform.settings import Settings


def build_pinecone(settings: Settings) -> PineconeStore:
    settings.require(
        "pinecone_api_key",
        "pinecone_index_name",
        "pinecone_namespace",
        "pinecone_cloud",
        "pinecone_region",
    )
    return PineconeStore(
        api_key=settings.pinecone_api_key.get_secret_value(),
        index_name=settings.pinecone_index_name,
        namespace=settings.pinecone_namespace,
        cloud=settings.pinecone_cloud,
        region=settings.pinecone_region,
    )


def build_chroma(settings: Settings) -> ChromaStore:
    settings.require("chroma_host", "chroma_collection")
    return ChromaStore(
        host=settings.chroma_host, port=settings.chroma_port, collection=settings.chroma_collection
    )


def build_stores(settings: Settings) -> list[VectorStore]:
    """Los almacenes donde la ingesta escribe, el principal primero.

    - `pinecone`: Pinecone y Chroma (réplica para el modo degradado).
    - `chroma`: solo Chroma; no requiere cuenta de Pinecone.
    - `pinecone-only`: solo Pinecone, sin respaldo.
    """
    if settings.vector_backend == "chroma":
        return [build_chroma(settings)]
    if settings.vector_backend == "pinecone-only":
        return [build_pinecone(settings)]
    return [build_pinecone(settings), build_chroma(settings)]


__all__ = ["ChromaStore", "PineconeStore", "VectorStore", "Where", "build_stores"]
