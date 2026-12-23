"""Búsqueda léxica (BM25) sobre los chunks guardados por la ingesta.

No depende de ninguna base vectorial: si Pinecone y Chroma no responden, o fallan los embeddings,
esta rama sigue funcionando.
"""

from __future__ import annotations

import asyncio
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from math import log

from ops_platform.rag.chunk_store import ChunkStore
from ops_platform.rag.models import Chunk, ScoredChunk
from ops_platform.rag.stores.base import Where

STOPWORDS = frozenset(
    """a al algo ante con contra cual cuales cuando cuanta cuanto cuantos de del desde donde el ella
    ellos
    en entre es esa ese eso esta este esto hay la las le les lo los me mi mis muy ni no nos o para
    pero por porque que quien se sin sobre su sus te tu un una uno unos unas y ya""".split()
)


def _strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def _stem(token: str) -> str:
    """Normalización mínima de plurales para el español (sin dependencias de lematización)."""
    if token.endswith("ciones") or token.endswith("siones"):
        return token[:-2]
    if len(token) > 3 and token.endswith("s"):
        return token[:-1]
    return token


def tokenize(text: str) -> list[str]:
    """Minúsculas, sin acentos, sin palabras vacías y con plurales unificados."""
    words = re.findall(r"[a-z0-9]+", _strip_accents(text).lower())
    return [
        _stem(w)
        for w in words
        if w not in STOPWORDS and _stem(w) not in STOPWORDS and (len(w) > 1 or w.isdigit())
    ]


def matches(chunk: Chunk, where: Where | None) -> bool:
    return not where or all(chunk.metadata.get(k) == v for k, v in where.items())


class BM25Index:
    """BM25 (Okapi) con el IDF no negativo de Lucene: `log(1 + (N - n + 0.5) / (n + 0.5))`.

    El IDF clásico se vuelve negativo para los términos presentes en más de la mitad de los
    documentos, y en corpus pequeños eso descarta aciertos legítimos.
    """

    def __init__(self, chunks: Sequence[Chunk], k1: float = 1.5, b: float = 0.75):
        self.chunks, self.k1, self.b = list(chunks), k1, b
        self._terms = [Counter(tokenize(c.text)) for c in self.chunks]
        self._lengths = [sum(t.values()) for t in self._terms]
        self._avg_length = sum(self._lengths) / len(self._lengths) if self._lengths else 0.0
        self._doc_freq: Counter[str] = Counter(term for t in self._terms for term in t)

    def _idf(self, term: str) -> float:
        n = self._doc_freq.get(term, 0)
        return log(1 + (len(self.chunks) - n + 0.5) / (n + 0.5))

    def _score(self, index: int, query_terms: set[str]) -> float:
        terms, length = self._terms[index], self._lengths[index]
        if not self._avg_length:
            return 0.0
        norm = self.k1 * (1 - self.b + self.b * length / self._avg_length)
        return sum(
            self._idf(t) * terms[t] * (self.k1 + 1) / (terms[t] + norm)
            for t in query_terms
            if t in terms
        )

    def search(self, query: str, top_k: int, where: Where | None = None) -> list[ScoredChunk]:
        query_terms = set(tokenize(query))
        if not self.chunks or not query_terms:
            return []
        scored = [
            (self._score(i, query_terms), chunk)
            for i, chunk in enumerate(self.chunks)
            if matches(chunk, where)
        ]
        # Con IDF positivo, puntuar más de 0 equivale a compartir al menos un término.
        scored = [(s, c) for s, c in scored if s > 0]
        scored.sort(key=lambda pair: -pair[0])
        return [
            ScoredChunk(**chunk.model_dump(), score=score, backend="bm25")
            for score, chunk in scored[:top_k]
        ]


class LexicalSearch:
    """BM25 que se reconstruye solo cuando una nueva ingesta cambia el manifiesto."""

    def __init__(self, chunk_store: ChunkStore):
        self.chunk_store = chunk_store
        self._index: BM25Index | None = None
        self._signature: tuple[int, int] | None = None
        self._lock = asyncio.Lock()

    async def _fresh_index(self) -> BM25Index:
        signature = await self.chunk_store.signature()
        async with self._lock:
            if self._index is None or signature != self._signature:
                chunks = await self.chunk_store.read_chunks()
                self._index = await asyncio.to_thread(BM25Index, chunks)
                self._signature = signature
            return self._index

    async def search(self, query: str, top_k: int, where: Where | None = None) -> list[ScoredChunk]:
        index = await self._fresh_index()
        return await asyncio.to_thread(index.search, query, top_k, where)
