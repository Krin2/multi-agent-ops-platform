"""Recorridos completos del grafo: camino feliz, rechazo con reintento y límites."""

import pytest
from langchain_core.messages import AIMessage

import scenarios
from conftest import make_settings
from fakes import FakeRetriever, scripted
from ops_platform.agents.models import AgentModels
from ops_platform.agents.state import initial_state
from ops_platform.graph import build_graph

SETTINGS = make_settings()


async def play(model, settings=SETTINGS, feedbacks: list | None = None) -> tuple[list[str], dict]:
    """Nodos visitados y estado final."""
    nodes, final = [], {}
    graph = build_graph(AgentModels(model, retry_delay=0), FakeRetriever(), settings)
    async for mode, chunk in graph.astream(
        initial_state(scenarios.QUERY), stream_mode=["updates", "values"]
    ):
        if mode == "updates":
            nodes += chunk
            if feedbacks is not None and "supervisor" in chunk:
                feedbacks.append(chunk["supervisor"].get("feedback", ""))
        else:
            final = chunk
    assert next(model.messages, None) is None, "quedaron respuestas del guion sin usar"
    return nodes, final


def agents_of(state: dict) -> list[str]:
    return [c["agent"] for c in state["contributions"]]


async def test_happy_path():
    nodes, state = await play(scenarios.happy_path())

    assert nodes == [
        "supervisor",
        "research",
        "supervisor",
        "analyst",
        "supervisor",
        "synthesizer",
        "validator",
    ]
    assert agents_of(state) == ["research", "analyst", "synthesizer"]
    assert state["task_completed"] and not state["warnings"]
    assert state["messages"][-1].content == state["final_answer"]


async def test_rejected_answer_goes_back_to_the_analyst():
    nodes, state = await play(scenarios.rejected_then_fixed())

    first_check = nodes.index("validator")
    assert nodes[first_check + 1 :] == [
        "supervisor",
        "analyst",
        "supervisor",
        "synthesizer",
        "validator",
    ]
    assert state["revisions"] == {"analyst": 1}
    assert state["final_answer"] == "Las ventas subieron 18,54 % [VEN-AROMA]."
    assert len(state["messages"]) == 2  # el borrador rechazado no llega al usuario


async def test_exhausted_revisions_end_with_warning():
    feedbacks = []
    _, state = await play(scenarios.analyst_never_satisfied(), feedbacks=feedbacks)

    assert agents_of(state) == ["research", "analyst"] * 3 + ["synthesizer"]
    assert state["revisions"] == {"research": 2, "analyst": 2}
    assert "Guarda: se cambia synthesize por research" in "\n".join(feedbacks)
    assert state["task_completed"]
    assert "agotó sus 2 revisiones" in state["final_answer"]


async def test_invalid_draft_is_delivered_flagged_after_retries():
    nodes, state = await play(scenarios.draft_never_valid())

    assert nodes.count("validator") == 3
    assert state["task_completed"]
    assert "sin superar la validación" in state["final_answer"]


async def test_step_limit_closes_without_asking_the_model():
    model = scripted(
        scenarios.decide("research"),
        *scenarios.research(),
        scenarios.decide("analyst"),
        *scenarios.analysis("486 - 410", "76 unidades más."),
        AIMessage("76 unidades más [VEN-AROMA]."),  # en el paso 3 no hay Decision
    )
    settings = make_settings(max_steps=3, recursion_limit=10)
    _, state = await play(model, settings)

    assert state["step_count"] == 3
    assert "límite de 3 pasos" in state["final_answer"]


async def test_research_uses_the_knowledge_tool_with_the_retriever():
    retriever = FakeRetriever()
    graph = build_graph(AgentModels(scenarios.happy_path(), retry_delay=0), retriever, SETTINGS)
    await graph.ainvoke(initial_state(scenarios.QUERY))
    assert retriever.queries == [("ventas cafetera Aroma X", None)]


@pytest.mark.parametrize("graph_input", [initial_state("hola")])
async def test_each_thread_keeps_its_own_state(graph_input):
    from langgraph.checkpoint.memory import InMemorySaver

    model = scenarios.happy_path()
    graph = build_graph(
        AgentModels(model, retry_delay=0), FakeRetriever(), SETTINGS, checkpointer=InMemorySaver()
    )
    config = {"configurable": {"thread_id": "t1"}}
    await graph.ainvoke(initial_state(scenarios.QUERY), config)
    saved = await graph.aget_state(config)
    assert saved.values["task_completed"] and saved.values["final_answer"]
    assert (await graph.aget_state({"configurable": {"thread_id": "otro"}})).values == {}


async def test_data_only_question_skips_the_analyst():
    model = scripted(
        scenarios.decide("research", analysis_needed=False),
        *scenarios.research(),
        scenarios.decide("synthesize", "La investigación alcanza.", analysis_needed=False),
        AIMessage("Las ventas fueron 410 y 486 unidades [VEN-AROMA]."),
    )
    nodes, state = await play(model)
    assert "analyst" not in nodes and state["task_completed"] and not state["warnings"]
