"""Herramientas del Investigador: la base de conocimiento (RAG) y, si hay clave, la web.

La búsqueda es asíncrona y usa el `HybridRetriever`. Entrada y salida son modelos Pydantic: el
agente recibe un JSON que siempre cumple `KnowledgeHit`, con el `id` que debe citar como fuente.
"""

from __future__ import annotations

import json
import logging
from typing import Literal, Protocol

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from ops_platform.errors import OpsPlatformError
from ops_platform.rag.retrieval import SearchResult
from ops_platform.settings import Settings

logger = logging.getLogger(__name__)

Category = Literal[
    "ventas", "stock", "resena", "nota_interna", "politica", "policies", "products", "suppliers"
]


class SearchKnowledgeInput(BaseModel):
    """Argumentos de `search_knowledge`."""

    query: str = Field(
        min_length=2,
        max_length=300,
        description='Consulta sobre un tema y un producto, por ejemplo "reseñas cafetera Aroma X".',
    )
    category: Category | None = Field(
        default=None, description="Restringe la búsqueda a una categoría de documentos (opcional)."
    )


class KnowledgeHit(BaseModel):
    """Un fragmento recuperado. `id` es lo que se cita como fuente."""

    id: str
    title: str
    content: str
    score: float


class Retriever(Protocol):
    async def search(self, query: str, *, where: dict | None = None) -> SearchResult: ...


def citation_id(chunk_metadata: dict, fallback: str) -> str:
    """`record_id` para registros (VEN-AROMA); `doc_id` para documentos (policies/devoluciones)."""
    return str(chunk_metadata.get("record_id") or chunk_metadata.get("doc_id") or fallback)


def to_hits(result: SearchResult) -> list[KnowledgeHit]:
    return [
        KnowledgeHit(
            id=citation_id(c.metadata, c.id.split("#")[0]),
            title=str(c.metadata.get("title", "")),
            content=c.text,
            score=round(c.score, 4),
        )
        for c in result.chunks
    ]


def build_search_knowledge(retriever: Retriever) -> BaseTool:
    """Herramienta `search_knowledge` ligada a un recuperador."""

    async def search_knowledge(query: str, category: Category | None = None) -> str:
        try:
            result = await retriever.search(
                query, where={"category": category} if category else None
            )
        except OpsPlatformError as error:
            return f"ERROR: la base de conocimiento no está disponible ({error})."
        hits = to_hits(result)
        if not hits:
            return "SIN_RESULTADOS: ningún documento coincide con la consulta."
        return json.dumps([h.model_dump() for h in hits], ensure_ascii=False)

    return StructuredTool.from_function(
        coroutine=search_knowledge,
        name="search_knowledge",
        description=(
            "Busca en la base de conocimiento de la tienda: ventas, stock, reseñas, notas, "
            "políticas, productos y proveedores. Usa una consulta por tema y nombra el producto. "
            "Devuelve JSON con los fragmentos; cita sus `id` como fuentes."
        ),
        args_schema=SearchKnowledgeInput,
    )


class SearchWebInput(BaseModel):
    query: str = Field(min_length=2, max_length=300, description="Consulta para internet.")


def build_search_web(settings: Settings) -> BaseTool:
    """Búsqueda web con Tavily (asíncrona). Solo se ofrece si hay `TAVILY_API_KEY`."""
    settings.require("tavily_api_key")

    async def search_web(query: str) -> str:
        from langchain_tavily import TavilySearch

        try:
            tavily = TavilySearch(
                max_results=4, tavily_api_key=settings.tavily_api_key.get_secret_value()
            )
            response = await tavily.ainvoke({"query": query})
            hits = [
                KnowledgeHit(id=r["url"], title=r["title"], content=r["content"], score=0.0)
                for r in response["results"]
            ]
        except Exception as error:  # red, cuota o clave: el agente debe poder seguir
            logger.warning("Búsqueda web fallida", extra={"error": type(error).__name__})
            return f"ERROR: la búsqueda web falló ({type(error).__name__})."
        return json.dumps([h.model_dump() for h in hits], ensure_ascii=False) or "SIN_RESULTADOS"

    return StructuredTool.from_function(
        coroutine=search_web,
        name="search_web",
        description="Busca en internet información externa que no esté en la base interna.",
        args_schema=SearchWebInput,
    )


def research_tools(retriever: Retriever, settings: Settings) -> list[BaseTool]:
    tools = [build_search_knowledge(retriever)]
    if settings.tavily_api_key is not None:
        tools.append(build_search_web(settings))
    return tools
