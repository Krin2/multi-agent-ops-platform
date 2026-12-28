"""Grafo jerárquico: el Supervisor delega y todos los especialistas vuelven a él."""

from __future__ import annotations

from typing import Literal

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from ops_platform.agents.analyst_agent import make_analyst_node
from ops_platform.agents.hitl import (
    approval,
    execute_action,
    make_propose_node,
    route_after_proposal,
    route_after_validator,
)
from ops_platform.agents.models import AgentModels
from ops_platform.agents.research_agent import make_research_node
from ops_platform.agents.state import OrchestratorState
from ops_platform.agents.supervisor import make_supervisor_node
from ops_platform.agents.synthesizer import make_synthesizer_node
from ops_platform.agents.validator import make_validator_node
from ops_platform.settings import Settings
from ops_platform.tools.knowledge import Retriever, research_tools


def route_from_supervisor(
    state: OrchestratorState,
) -> Literal["research", "analyst", "synthesize"]:
    return state["next_agent"]


def build_graph(
    models: AgentModels,
    retriever: Retriever,
    settings: Settings,
    *,
    checkpointer=None,
) -> CompiledStateGraph:
    """Compila el orquestador. `checkpointer` es obligatorio para pausar en `interrupt()`."""
    builder = StateGraph(OrchestratorState)
    builder.add_node("supervisor", make_supervisor_node(models, settings))
    builder.add_node("research", make_research_node(models, research_tools(retriever, settings)))
    builder.add_node("analyst", make_analyst_node(models))
    builder.add_node("synthesizer", make_synthesizer_node(models))
    builder.add_node("validator", make_validator_node(settings))
    builder.add_node("propose_action", make_propose_node(models, retriever))
    builder.add_node("approval", approval)
    builder.add_node("execute_action", execute_action)

    builder.add_edge(START, "supervisor")
    builder.add_conditional_edges(
        "supervisor",
        route_from_supervisor,
        {"research": "research", "analyst": "analyst", "synthesize": "synthesizer"},
    )
    builder.add_edge("research", "supervisor")
    builder.add_edge("analyst", "supervisor")
    builder.add_edge("synthesizer", "validator")
    builder.add_conditional_edges(
        "validator",
        route_after_validator,
        {"supervisor": "supervisor", "propose_action": "propose_action", "__end__": END},
    )
    builder.add_conditional_edges(
        "propose_action", route_after_proposal, {"approval": "approval", "__end__": END}
    )
    builder.add_edge("approval", "execute_action")
    builder.add_edge("execute_action", END)
    graph = builder.compile(checkpointer=checkpointer)
    return graph.with_config(recursion_limit=settings.recursion_limit)  # type: ignore[return-value]


def mermaid(graph: CompiledStateGraph) -> str:
    """Diagrama del grafo compilado; el README lo incluye y una prueba verifica que coincida."""
    return graph.get_graph().draw_mermaid().strip()
