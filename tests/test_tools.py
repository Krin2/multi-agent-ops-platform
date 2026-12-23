import json

import pytest

from conftest import make_settings
from fakes import FakeRetriever
from ops_platform.errors import ProviderUnavailableError
from ops_platform.tools.compute import analizar_sentimiento, calcular, estadisticas
from ops_platform.tools.knowledge import SearchKnowledgeInput, research_tools


async def test_knowledge_tool_returns_citable_hits():
    retriever = FakeRetriever()
    (tool, *_) = research_tools(retriever, make_settings())
    hits = json.loads(await tool.ainvoke({"query": "ventas cafetera Aroma X"}))
    assert hits[0]["id"] == "VEN-AROMA" and "486" in hits[0]["content"]
    assert set(hits[0]) == {"id", "title", "content", "score"}


async def test_knowledge_tool_filters_by_category():
    retriever = FakeRetriever()
    (tool, *_) = research_tools(retriever, make_settings())
    hits = json.loads(await tool.ainvoke({"query": "ventas stock", "category": "politica"}))
    assert [h["id"] for h in hits] == ["POL-STOCK"]
    assert retriever.queries[-1][1] == {"category": "politica"}


async def test_knowledge_tool_reports_no_results_and_outages():
    (tool, *_) = research_tools(FakeRetriever(), make_settings())
    assert (await tool.ainvoke({"query": "zzzz"})).startswith("SIN_RESULTADOS")
    down = FakeRetriever(fail=ProviderUnavailableError("sin índices"))
    (tool, *_) = research_tools(down, make_settings())
    assert (await tool.ainvoke({"query": "ventas"})).startswith("ERROR")


def test_tool_input_is_validated():
    with pytest.raises(ValueError):
        SearchKnowledgeInput(query="x")
    with pytest.raises(ValueError):
        SearchKnowledgeInput(query="ventas", category="inventada")


def test_web_search_only_with_key():
    assert [t.name for t in research_tools(FakeRetriever(), make_settings())] == [
        "search_knowledge"
    ]
    with_key = make_settings(tavily_api_key="x")
    assert [t.name for t in research_tools(FakeRetriever(), with_key)] == [
        "search_knowledge",
        "search_web",
    ]


def test_calculator():
    assert calcular.invoke({"expresion": "(486 - 410) / 410 * 100"}).endswith("= 18.5366")


@pytest.mark.parametrize(
    "expression",
    ["1/0", "__import__('os')", "9**999", "2 +", "(-8)**0.5", "1e308*10", "True + 1"],
)
def test_calculator_rejects(expression):
    assert calcular.invoke({"expresion": expression}).startswith("ERROR")


def test_statistics():
    result = json.loads(estadisticas.invoke({"valores": [320, 355, 410, 486]}))
    assert result["total"] == 1571
    assert result["variacion_por_periodo_pct"][-1] == 18.54
    assert result["variacion_total_pct"] == 51.88
    assert estadisticas.invoke({"valores": [1]}).startswith("ERROR")


def test_sentiment():
    reviews = [
        "Excelente cafetera, la recomiendo",
        "Llegó rota y no funciona",
        "No es mala, el café sale muy bien",
        "Muy ruidosa y lenta",
    ]
    result = json.loads(analizar_sentimiento.invoke({"textos": reviews}))
    assert [r["sentimiento"] for r in result["por_texto"]] == [
        "positivo",
        "negativo",
        "positivo",
        "negativo",
    ]
    assert result["positivos_pct"] == 50.0
    assert analizar_sentimiento.invoke({"textos": []}).startswith("ERROR")
