"""Carga de documentos fuente. Cada loader expone `load() -> list[Document]` (protocolo `Loader`).

Formatos:

- `.md`: un documento por archivo. Admite una cabecera opcional entre líneas `---` con pares
  `clave: valor` (p. ej. `product`, `category`, `tags: a, b`) que pasan a la metadata.
- `.pdf`: un documento por archivo; se guarda dónde empieza cada página para que cada chunk
  indique la página donde comienza.
- `.json` / `.jsonl`: un documento por registro.

Todos fijan `source` (ruta relativa), `doc_id` y `category` (la primera carpeta, o `general`).
La lectura de archivos es síncrona: la ingesta la ejecuta en un hilo aparte (`asyncio.to_thread`).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Protocol

from langchain_core.documents import Document
from pypdf import PdfReader

PAGE_SEPARATOR = "\n"  # con "\n\n" el splitter cortaría siempre en cada página
PAGE_MAP_KEY = "page_map"  # interno: [(offset, página)]; el chunking lo convierte en `page`
RESERVED_KEYS = {"source", "doc_id", "chunk_id", "chunk_index", "text"}  # los fija la ingesta
LIST_FIELDS = {"tags"}  # campos de la cabecera que son listas separadas por comas


class Loader(Protocol):
    def load(self) -> list[Document]: ...


def _category(rel: Path) -> str:
    """Primera carpeta del archivo ('general' si está en la raíz)."""
    return rel.parts[0] if len(rel.parts) > 1 else "general"


def _is_filterable(value: Any) -> bool:
    """Tipos aceptados como metadata: str, número, bool o lista de str."""
    return isinstance(value, str | int | float | bool) or (
        isinstance(value, list) and all(isinstance(v, str) for v in value)
    )


def parse_front_matter(text: str) -> tuple[dict[str, Any], str]:
    """Separa la cabecera `---` opcional del cuerpo. Sin cabecera, devuelve `({}, text)`."""
    match = re.match(r"\A---\r?\n(.*?)\r?\n---\r?\n", text, re.DOTALL)
    if not match:
        return {}, text
    meta: dict[str, Any] = {}
    for line in match.group(1).splitlines():
        key, sep, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if not sep or not key or key in RESERVED_KEYS:
            continue
        meta[key] = (
            [v.strip() for v in value.split(",") if v.strip()] if key in LIST_FIELDS else value
        )
    return meta, text[match.end() :]


class MarkdownLoader:
    def __init__(self, root: Path):
        self.root = Path(root)

    def load(self) -> list[Document]:
        docs = []
        for path in sorted(self.root.rglob("*.md")):
            rel = path.relative_to(self.root)
            header, body = parse_front_matter(path.read_text(encoding="utf-8"))
            metadata = {
                "category": _category(rel),
                **header,
                "source": rel.as_posix(),
                "doc_id": rel.with_suffix("").as_posix(),
            }
            docs.append(Document(page_content=body.strip(), metadata=metadata))
        return docs


class PdfLoader:
    """Las páginas sin texto (escaneadas) se omiten y quedan registradas en `skipped_pages`."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.skipped_pages: list[tuple[str, int]] = []

    def load(self) -> list[Document]:
        self.skipped_pages = []
        docs = []
        for path in sorted(self.root.rglob("*.pdf")):
            rel = path.relative_to(self.root)
            reader = PdfReader(path)
            if reader.is_encrypted and not reader.decrypt(""):
                raise ValueError(
                    f"{rel.as_posix()} está cifrado con contraseña: no se puede indexar"
                )
            title = (reader.metadata.title if reader.metadata else None) or ""
            texts: list[str] = []
            page_map: list[tuple[int, int]] = []
            offset = 0
            for number, page in enumerate(reader.pages, start=1):
                text = self._clean(page.extract_text() or "")
                if not text:
                    self.skipped_pages.append((rel.as_posix(), number))
                    continue
                page_map.append((offset, number))
                texts.append(text)
                offset += len(text) + len(PAGE_SEPARATOR)
            if not texts:
                continue
            metadata: dict[str, Any] = {
                "source": rel.as_posix(),
                "doc_id": rel.with_suffix("").as_posix(),
                "category": _category(rel),
                "total_pages": len(reader.pages),
                PAGE_MAP_KEY: page_map,
            }
            if title:
                metadata["title"] = title
            docs.append(Document(page_content=PAGE_SEPARATOR.join(texts), metadata=metadata))
        return docs

    @staticmethod
    def _clean(text: str) -> str:
        text = re.sub(r"[ \t]+", " ", text.replace("\x00", ""))
        return re.sub(r"\n{3,}", "\n\n", text).strip()


class JsonLoader:
    """Registros de `.json` (lista de objetos) o `.jsonl` (un objeto por línea).

    Cada registro es un documento: `text` es el contenido (con `title` como encabezado si existe)
    y el resto de campos escalares, o listas de texto como `tags`, pasan a la metadata.
    `doc_id` = `<archivo>/<id>`.
    """

    def __init__(self, root: Path, *, text_key: str = "text", id_key: str = "id"):
        self.root, self.text_key, self.id_key = Path(root), text_key, id_key

    def load(self) -> list[Document]:
        docs = []
        for path in sorted([*self.root.rglob("*.json"), *self.root.rglob("*.jsonl")]):
            rel = path.relative_to(self.root)
            seen: set[str] = set()
            for index, record in enumerate(self._read(path)):
                where = f"{rel.as_posix()}[{index}]"
                text = record.get(self.text_key)
                if not isinstance(text, str) or not text.strip():
                    raise ValueError(f"{where}: falta el campo '{self.text_key}' (o está vacío)")
                record_id = str(record.get(self.id_key, index))
                if record_id in seen:
                    raise ValueError(f"{where}: id duplicado {record_id!r}")
                seen.add(record_id)
                title = record.get("title")
                body = (
                    f"# {title}\n\n{text.strip()}"
                    if isinstance(title, str) and title
                    else text.strip()
                )
                category = record.get("category")
                metadata = {
                    **{
                        k: v
                        for k, v in record.items()
                        if k not in {self.text_key, self.id_key} | RESERVED_KEYS
                        and _is_filterable(v)
                    },
                    "source": rel.as_posix(),
                    "doc_id": f"{rel.with_suffix('').as_posix()}/{record_id}",
                    "category": category
                    if isinstance(category, str) and category
                    else _category(rel),
                    "record_id": record_id,
                }
                docs.append(Document(page_content=body, metadata=metadata))
        return docs

    @staticmethod
    def _read(path: Path) -> list[dict]:
        raw = path.read_text(encoding="utf-8-sig")
        records = (
            [json.loads(line) for line in raw.splitlines() if line.strip()]
            if path.suffix == ".jsonl"
            else json.loads(raw)
        )
        if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
            raise ValueError(f"{path.name}: se esperaba una lista de objetos JSON")
        return records


class CompositeLoader:
    """Combina loaders y rechaza que dos archivos distintos produzcan el mismo `doc_id`."""

    def __init__(self, loaders: list[Loader]):
        self.loaders = loaders

    def load(self) -> list[Document]:
        docs: list[Document] = []
        owner: dict[str, str] = {}
        for loader in self.loaders:
            for doc in loader.load():
                doc_id, source = doc.metadata["doc_id"], doc.metadata["source"]
                if owner.setdefault(doc_id, source) != source:
                    raise ValueError(f"doc_id repetido {doc_id!r}: {owner[doc_id]} y {source}")
                docs.append(doc)
        return docs


def default_loader(root: Path) -> CompositeLoader:
    """Markdown, PDF y JSON/JSONL de `root`; cada loader toma solo sus extensiones."""
    return CompositeLoader([MarkdownLoader(root), PdfLoader(root), JsonLoader(root)])
