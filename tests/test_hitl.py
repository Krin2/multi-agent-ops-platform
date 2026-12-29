"""Aprobación humana: el grafo pausa, reanuda y no ejecuta nada sin aprobación."""

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

import scenarios
from conftest import make_settings
from fakes import FakeRetriever, call, scripted
from ops_platform.agents.hitl import build_proposal, explicit_quantity, requests_action
from ops_platform.graph import AgentModels, build_graph, initial_state

SETTINGS = make_settings()
ORDER_QUERY = "Analiza las ventas de la Aroma X y genera una orden de reposición de 100 unidades."
THREAD = {"configurable": {"thread_id": "t1"}}


def critical_model(product="Cafetera Aroma X", quantity=100):
    return scripted(
        scenarios.decide("research"),
        *scenarios.research(),
        scenarios.decide("analyst"),
        *scenarios.analysis("486 - 410", "Se vendieron 76 unidades más."),
        scenarios.decide("synthesize"),
        AIMessage("Las ventas subieron 76 unidades [VEN-AROMA]."),
        call("OrderProposal", product=product, quantity=quantity, rationale="Crecen las ventas."),
    )


def graph_for(model):
    return build_graph(
        AgentModels(model, retry_delay=0), FakeRetriever(), SETTINGS, checkpointer=InMemorySaver()
    )


def test_detects_requests_to_execute_an_order():
    assert requests_action(ORDER_QUERY)
    assert requests_action("Crea un pedido al proveedor de la Aroma X")
    assert not requests_action("¿Conviene ampliar el stock de la Aroma X?")


async def test_proposal_cost_is_computed_in_code():
    retriever = FakeRetriever()
    proposal = await build_proposal(retriever, "cafetera aroma x", 100, "motivo")
    assert proposal["total_cost_usd"] == 6800.0  # 100 × 68 USD de la base
    assert proposal["supplier_lead_days"] == 45
    assert await build_proposal(retriever, "Producto Inventado", 10, "x") is None
    assert await build_proposal(retriever, "Cafetera Aroma X", 0, "x") is None
    assert await build_proposal(retriever, "Cafetera Aroma X", 5001, "x") is None


@pytest.mark.parametrize("name", ["Aroma X", "  cafetera   AROMA x ", "Cafetera Aroma X"])
async def test_an_abbreviated_product_name_still_resolves_to_the_stock_record(name):
    proposal = await build_proposal(FakeRetriever(), name, 100, "motivo")
    assert proposal is not None and proposal["product"] == "Cafetera Aroma X"


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("Analiza las ventas y genera una orden de 100 unidades", 100),
        ("Create a restock order for 1,500 units", 1500),
        ("Pide 50 unidades o 60 unidades", None),  # ambigua: se queda con la del modelo
        ("Genera una orden de reposición", None),
    ],
)
def test_explicit_quantity_is_read_from_the_request(query, expected):
    assert explicit_quantity(query) == expected


async def test_the_product_can_be_found_in_the_request_text():
    retriever = FakeRetriever()
    text = "Analiza las ventas de la cafetera Aroma X y genera una orden"
    proposal = await build_proposal(retriever, text, 100, "motivo")
    assert proposal is not None and proposal["product"] == "Cafetera Aroma X"
    assert await build_proposal(retriever, "genera una orden de 100 unidades", 100, "x") is None


async def test_a_wrong_product_name_from_the_model_is_recovered_from_the_request():
    model = scripted(
        scenarios.decide("research"),
        *scenarios.research(),
        scenarios.decide("analyst"),
        *scenarios.analysis("486 - 410", "Se vendieron 76 unidades más."),
        scenarios.decide("synthesize"),
        AIMessage("Las ventas subieron 76 unidades [VEN-AROMA]."),
        call("OrderProposal", product="Producto que no existe", quantity=7, rationale="Crecen."),
    )
    paused = await graph_for(model).ainvoke(initial_state(ORDER_QUERY), THREAD)
    proposal = paused["__interrupt__"][0].value["proposal"]
    assert proposal["product"] == "Cafetera Aroma X"
    assert proposal["quantity"] == 100  # la cantidad escrita (100) manda sobre la del modelo (7)


async def test_an_unrelated_or_empty_product_is_not_guessed():
    assert await build_proposal(FakeRetriever(), "Molinillo Zeta", 10, "x") is None
    assert await build_proposal(FakeRetriever(), "", 10, "x") is None


async def test_graph_pauses_before_executing_and_resumes_when_approved():
    graph = graph_for(critical_model())

    paused = await graph.ainvoke(initial_state(ORDER_QUERY), THREAD)

    (interruption,) = paused["__interrupt__"]
    assert interruption.value["proposal"]["total_cost_usd"] == 6800.0
    assert (await graph.aget_state(THREAD)).next == ("approval",)
    assert not paused["order"]  # nada se ejecutó mientras esperaba

    done = await graph.ainvoke(Command(resume={"approved": True, "comment": "ok"}), THREAD)

    assert done["order"]["status"] == "EMITIDA"
    assert done["order"]["order_id"] in done["final_answer"]


async def test_rejection_executes_nothing():
    graph = graph_for(critical_model())
    await graph.ainvoke(initial_state(ORDER_QUERY), THREAD)

    done = await graph.ainvoke(
        Command(resume={"approved": False, "comment": "Presupuesto"}), THREAD
    )

    assert not done["order"]
    assert "rechazada" in done["final_answer"] and "Presupuesto" in done["final_answer"]


@pytest.mark.parametrize("resume", ["sí", {"approved": "true"}, {"approved": 1}, {}])
async def test_anything_but_an_explicit_true_counts_as_rejection(resume):
    graph = graph_for(critical_model())
    await graph.ainvoke(initial_state(ORDER_QUERY), THREAD)
    done = await graph.ainvoke(Command(resume=resume), THREAD)
    assert not done["order"]


async def test_invalid_proposal_ends_without_pausing():
    # Ni el modelo ni la consulta identifican un producto de la base: no se adivina.
    graph = graph_for(critical_model(product="Cosa Inexistente"))
    done = await graph.ainvoke(
        initial_state("Genera una orden de reposición de 100 unidades."), THREAD
    )
    assert "__interrupt__" not in done
    assert "No se generó la orden" in done["final_answer"]


async def test_plain_recommendation_never_pauses():
    model = scripted(
        scenarios.decide("research"),
        *scenarios.research(),
        scenarios.decide("analyst"),
        *scenarios.analysis("486 - 410", "Se vendieron 76 unidades más."),
        scenarios.decide("synthesize"),
        AIMessage("Las ventas subieron 76 unidades [VEN-AROMA]."),
    )
    done = await graph_for(model).ainvoke(initial_state("¿Conviene ampliar el stock?"), THREAD)
    assert "__interrupt__" not in done
    assert done["task_completed"] and not done["order"]


async def test_the_order_is_emitted_exactly_once_across_resumes():
    graph = graph_for(critical_model())
    await graph.ainvoke(initial_state(ORDER_QUERY), THREAD)
    first = await graph.ainvoke(Command(resume={"approved": True}), THREAD)
    state = await graph.aget_state(THREAD)
    assert state.next == () and state.values["order"]["order_id"] == first["order"]["order_id"]
