"""Chunking por tokens con metadata de posición (chunk_id, chunk_index, section, page)."""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Callable
from functools import cache

import tiktoken
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from ops_platform.rag.loaders import PAGE_MAP_KEY
from ops_platform.rag.models import Chunk

_HEADING = re.compile(r"^#{1,4}\s+(.*?)\s*$", re.M)


@cache
def _encoding() -> tiktoken.Encoding:
    return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    """Tokens cl100k_base: el mismo conteo que usa el splitter y los embeddings de OpenAI."""
    return len(_encoding().encode(text, disallowed_special=()))


def extract_section(text: str, fallback: str = "") -> str:
    """Primer encabezado Markdown del texto, o `fallback` si no tiene."""
    headings = _HEADING.findall(text)
    return headings[0] if headings else fallback


def start_page(page_map: list[tuple[int, int]], char_index: int, fallback: int) -> int:
    """Página donde cae `char_index`, dado el mapa [(offset de inicio, página)]."""
    if char_index < 0:
        return fallback
    offsets = [offset for offset, _ in page_map]
    return page_map[max(bisect_right(offsets, char_index) - 1, 0)][1]


def locate_chunks(parts: list[Document], text: str) -> list[Document]:
    """Anota `start_index`: la posición de cada chunk en `text` (-1 si no se encuentra).

    No se usa `add_start_index` del splitter porque devuelve -1 cuando el solapamiento real
    (en tokens) supera el estimado en caracteres. Cada chunk empieza después del anterior.
    """
    previous = -1
    for part in parts:
        index = text.find(part.page_content, previous + 1)
        part.metadata["start_index"] = index
        if index >= 0:
            previous = index
    return parts


def merge_small_chunks(
    parts: list[Document],
    text: str,
    *,
    min_tokens: int,
    max_tokens: int,
    count: Callable[[str], int] = count_tokens,
) -> list[Document]:
    """Fusiona cada chunk de menos de `min_tokens` con su vecino mientras no pase de `max_tokens`.

    El chunk fusionado es el tramo contiguo del texto original, así el solapamiento del splitter
    no queda duplicado.
    """
    starts = [p.metadata.get("start_index", -1) for p in parts]
    if min_tokens <= 0 or len(parts) < 2 or min(starts) < 0:
        return parts
    merged: list[tuple[int, int, Document]] = []
    for part, start in zip(parts, starts, strict=True):
        end = start + len(part.page_content)
        if merged:
            prev_start, prev_end, prev = merged[-1]
            small = (
                count(text[prev_start:prev_end]) < min_tokens
                or count(part.page_content) < min_tokens
            )
            if small and count(text[prev_start:end]) <= max_tokens:
                merged[-1] = (prev_start, max(prev_end, end), prev)
                continue
        merged.append((start, end, part))
    return [Document(page_content=text[s:e], metadata=dict(p.metadata)) for s, e, p in merged]


def chunk_documents(
    docs: list[Document],
    *,
    chunk_size: int,
    chunk_overlap: int,
    min_tokens: int = 0,
    max_tokens: int | None = None,
) -> list[Chunk]:
    """Divide los documentos y devuelve chunks con ids deterministas `<doc_id>#<posición>`."""
    max_tokens = max_tokens or chunk_size
    splitter = RecursiveCharacterTextSplitter.from_tiktoken_encoder(
        encoding_name="cl100k_base",
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n## ", "\n### ", "\n\n", "\n", " ", ""],
    )
    chunks: list[Chunk] = []
    for doc in docs:
        page_map = doc.metadata.get(PAGE_MAP_KEY)
        # El mapa de páginas no es metadata válida de una base vectorial: no pasa a los chunks.
        clean = Document(
            page_content=doc.page_content,
            metadata={k: v for k, v in doc.metadata.items() if k != PAGE_MAP_KEY},
        )
        parts = locate_chunks(splitter.split_documents([clean]), clean.page_content)
        parts = merge_small_chunks(
            parts, clean.page_content, min_tokens=min_tokens, max_tokens=max_tokens
        )
        if page_map:
            last = page_map[0][1]
            for part in parts:
                last = part.metadata["page"] = start_page(
                    page_map, part.metadata["start_index"], last
                )
        section = ""  # un chunk sin encabezado hereda el del chunk anterior
        for index, part in enumerate(parts):
            metadata = {k: v for k, v in part.metadata.items() if k != "start_index"}
            doc_id = str(metadata["doc_id"])
            section = extract_section(part.page_content, fallback=section)
            metadata.update(chunk_index=index, chunk_id=f"{doc_id}#{index}")
            if section:
                metadata["section"] = section
            chunks.append(Chunk(id=f"{doc_id}#{index}", text=part.page_content, metadata=metadata))
    return chunks
