"""Nodos de los especialistas por separado, con modelo guionado y recuperador falso."""

import json

import pytest
from langchain_core.messages import HumanMessage

from fakes import FakeRetriever, call, report, scripted
from ops_platform.agents.analyst_agent import make_analyst_node
from ops_platform.agents.models import AgentModels
from ops_platform.agents.research_agent import make_research_node
from ops_platform.agents.state import initial_state
from ops_platform.tools.knowledge import build_search_knowledge


def state(**changes) -> dict:
    base = initial_state("¿Conviene ampliar el stock de la Aroma X?")
    history = [HumanMessage("consulta vieja")]
    base["messages"] = [*history, *base["messages"]]
    return {**base, "instruction": "Busca las ventas", "step_count": 1, **changes}


def only(result: dict) -> dict:
    (contribution,) = result["contributions"]
    return contribution


def research_node(model):
    return make_research_node(
        AgentModels(model, retry_delay=0), [build_search_knowledge(FakeRetriever())]
    )


async def test_research_records_tool_calls_and_rejects_invented_sources():
    model = scripted(
        call("search_knowledge", query="ventas cafetera Aroma X"),
        report("Ventas: 486", ["VEN-AROMA", "INVENTADO"]),
    )
    contribution = only(await research_node(model)(state()))

    assert contribution["status"] == "ok"
    assert contribution["sources"] == ["VEN-AROMA"]
    assert contribution["tool_calls"][0].startswith("search_knowledge(")
    assert "486" in contribution["tool_results"][0]
    assert model.tool_names == ["search_knowledge", "SpecialistReport"]


async def test_specialist_receives_instruction_but_not_history():
    model = scripted(report("nada", [], missing="ventas"))
    contribution = only(await research_node(model)(state()))

    sent = " ".join(m.text for m in model.received[0])
    assert "Busca las ventas" in sent and "Aroma X" in sent
    assert "consulta vieja" not in sent
    assert contribution["status"] == "needs_data"
    assert "FALTA: ventas" in contribution["output"]


async def test_report_without_evidence_is_not_ok():
    contribution = only(await research_node(scripted(report("486", ["VEN-AROMA"])))(state()))
    assert contribution["status"] == "error"
    assert contribution["sources"] == []


async def test_analyst_uses_research_documents_and_its_own_tools():
    documents = json.dumps([{"id": "VEN-AROMA", "content": "410 y 486"}])
    research = {
        "agent": "research",
        "step": 1,
        "instruction": "i",
        "output": "resumen",
        "sources": ["VEN-AROMA"],
        "tool_calls": [],
        "tool_results": [documents],
        "status": "ok",
    }
    model = scripted(
        call("calcular", expresion="(486 - 410) / 410 * 100"),
        report("Creció 18.54 %", ["VEN-AROMA"]),
    )
    node = make_analyst_node(AgentModels(model, retry_delay=0))
    contribution = only(await node(state(contributions=[research], step_count=2)))

    assert contribution["status"] == "ok"
    assert contribution["step"] == 2
    assert contribution["tool_results"][0].endswith("= 18.5366")
    assert "VEN-AROMA" in model.received[0][-1].text
    assert "search_knowledge" not in model.tool_names


async def test_analyst_revision_keeps_previous_evidence():
    previous = {
        "agent": "analyst",
        "step": 1,
        "instruction": "i",
        "output": "Creció 18.54 %",
        "sources": [],
        "tool_calls": [],
        "tool_results": ["x = 18.5366"],
        "status": "ok",
    }
    research = {
        **previous,
        "agent": "research",
        "tool_results": [json.dumps([{"id": "VEN-AROMA"}])],
    }
    model = scripted(report("Creció 18.54 %", ["VEN-AROMA"]))
    node = make_analyst_node(AgentModels(model, retry_delay=0))
    contribution = only(await node(state(contributions=[research, previous])))

    assert contribution["status"] == "ok"
    assert contribution["tool_results"] == ["x = 18.5366"]


@pytest.mark.parametrize("loops", [30])
async def test_agent_that_never_reports_is_cut_off(loops):
    model = scripted(*[call("search_knowledge", query="ventas") for _ in range(loops)])
    contribution = only(await research_node(model)(state()))
    assert contribution["status"] == "error"
    assert "agotó" in contribution["output"]
