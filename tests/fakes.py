"""Modelo falso con respuestas guionadas, para probar sin costo."""

from itertools import count

from langchain_core.language_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

_ids = count()


class ScriptedModel(GenericFakeChatModel):
    """Devuelve los mensajes en orden y guarda lo que recibió."""

    received: list = []
    tool_names: list = []

    def bind_tools(self, tools, **kwargs):
        self.tool_names = [
            t.__name__ if isinstance(t, type) else getattr(t, "name", None) or t["function"]["name"]
            for t in tools
        ]
        return self

    def _generate(self, messages, *args, **kwargs):
        self.received = [*self.received, messages]
        return super()._generate(messages, *args, **kwargs)


def call(name: str, **args) -> AIMessage:
    """Mensaje del modelo que pide una herramienta."""
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": f"c{next(_ids)}"}])


def report(summary: str, sources: list[str], missing: str = "") -> AIMessage:
    return call("SpecialistReport", summary=summary, sources=sources, missing=missing)


def scripted(*messages: AIMessage) -> ScriptedModel:
    return ScriptedModel(messages=iter(messages))


class FakeRetriever:
    """Recuperador con documentos fijos: los que comparten alguna palabra con la consulta."""

    DOCS = {
        "VEN-AROMA": (
            "Ventas trimestrales oficiales de la cafetera Aroma X",
            "Unidades vendidas: cuarto trimestre 2025: 320; primer trimestre 2026: 355; "
            "segundo trimestre 2026: 410; tercer trimestre 2026: 486.",
            "ventas",
        ),
        "STK-AROMA": (
            "Stock y costos de la cafetera Aroma X",
            "Stock actual: 140 unidades. Costo de compra: 68 dólares por unidad. "
            "Plazo de reposición del proveedor: 45 días.",
            "stock",
        ),
        "POL-STOCK": (
            "Política de reposición de stock",
            "Conviene ampliar el stock cuando las ventas crecen más de 10 por ciento.",
            "politica",
        ),
    }

    def __init__(self, fail: Exception | None = None):
        self.queries: list[tuple[str, dict | None]] = []
        self.fail = fail

    async def search(self, query, *, where=None, **_):
        from ops_platform.rag.models import ScoredChunk
        from ops_platform.rag.retrieval import SearchResult

        self.queries.append((query, where))
        if self.fail:
            raise self.fail
        words = set(query.lower().split())
        chunks = [
            ScoredChunk(
                id=f"records/{rid}#0",
                text=text,
                score=1.0,
                backend="fake",
                metadata={
                    "record_id": rid,
                    "title": title,
                    "category": cat,
                    "product": "Cafetera Aroma X" if "Aroma" in title else "General",
                },
            )
            for rid, (title, text, cat) in self.DOCS.items()
            if (where is None or where.get("category") == cat)
            and words & set((title + " " + text).lower().split())
        ]
        return SearchResult(query=query, mode="hybrid", chunks=chunks)
