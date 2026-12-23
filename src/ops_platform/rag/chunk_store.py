"""Almacén local de chunks y manifiesto de la última ingesta.

Es la fuente del índice léxico (BM25) y no depende de ninguna base vectorial: si Pinecone y
Chroma caen, la recuperación léxica sigue funcionando. El manifiesto registra qué versión del
corpus se indexó y en qué almacenes tuvo éxito.
"""

from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field

from ops_platform.rag.models import Chunk

CHUNKS_FILE = "chunks.jsonl"
MANIFEST_FILE = "manifest.json"


class StoreStatus(BaseModel):
    ok: bool
    count: int = 0
    error: str | None = None


class Manifest(BaseModel):
    version: str = Field(
        description="Hash del contenido, de los metadatos y del modelo de embeddings"
    )
    embedding_model: str
    dimension: int
    chunk_count: int
    created_at: datetime
    stores: dict[str, StoreStatus]


class ChunkStore:
    def __init__(self, directory: Path):
        self.directory = Path(directory)

    def _write_atomic(self, name: str, content: str) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        tmp = self.directory / f"{name}.tmp"
        tmp.write_text(content, encoding="utf-8", newline="\n")
        os.replace(tmp, self.directory / name)  # nunca queda un archivo a medio escribir

    def _write(self, chunks: list[Chunk], manifest: Manifest) -> None:
        self._write_atomic(CHUNKS_FILE, "".join(c.model_dump_json() + "\n" for c in chunks))
        self._write_atomic(MANIFEST_FILE, manifest.model_dump_json(indent=2))

    def _read_chunks(self) -> list[Chunk]:
        path = self.directory / CHUNKS_FILE
        if not path.is_file():
            return []
        return [
            Chunk.model_validate_json(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def _read_manifest(self) -> Manifest | None:
        path = self.directory / MANIFEST_FILE
        if not path.is_file():
            return None
        return Manifest.model_validate(json.loads(path.read_text(encoding="utf-8")))

    def _signature(self) -> tuple[int, int] | None:
        try:
            stat = (self.directory / MANIFEST_FILE).stat()
        except FileNotFoundError:
            return None
        return stat.st_mtime_ns, stat.st_size

    async def signature(self) -> tuple[int, int] | None:
        """Identifica la última ingesta sin leerla: indica si hay que reconstruir un índice."""
        return await asyncio.to_thread(self._signature)

    async def write(self, chunks: list[Chunk], manifest: Manifest) -> None:
        await asyncio.to_thread(self._write, chunks, manifest)

    async def read_chunks(self) -> list[Chunk]:
        return await asyncio.to_thread(self._read_chunks)

    async def read_manifest(self) -> Manifest | None:
        return await asyncio.to_thread(self._read_manifest)
