"""Recuperación aumentada (RAG).

Ingesta, chunking, índices (Pinecone y Chroma), búsqueda híbrida, rerank y degradación.
"""

from ops_platform.rag.chunk_store import ChunkStore, Manifest
from ops_platform.rag.models import Chunk, ScoredChunk
from ops_platform.rag.pipeline import IngestPipeline, IngestReport

__all__ = ["Chunk", "ChunkStore", "IngestPipeline", "IngestReport", "Manifest", "ScoredChunk"]
