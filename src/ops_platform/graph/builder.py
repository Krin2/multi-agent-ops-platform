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


ROLES = {
    "supervisor": "orchestrator",
    "research": "specialist",
    "analyst": "specialist",
    "synthesizer": "output",
    "validator": "output",
    "propose_action": "hitl",
    "approval": "hitl",
    "execute_action": "hitl",
}
ROLE_STYLES = {
    "orchestrator": "fill:#e0dcff,stroke:#4f46e5,stroke-width:2px,color:#171a2b",
    "specialist": "fill:#d6ecff,stroke:#2b7bd6,color:#171a2b",
    "output": "fill:#d9f3e6,stroke:#0f8a5f,color:#171a2b",
    "hitl": "fill:#ffe9c2,stroke:#d9820b,stroke-width:2px,color:#171a2b",
}
ROLE_LEGEND = {
    "orchestrator": "Orquestador",
    "specialist": "Especialista (usa herramientas)",
    "output": "Respuesta y validación",
    "hitl": "Humano en el bucle",
}
FIXED_EDGE = "stroke:#6b7280,stroke-width:2px"
CONDITIONAL_EDGE = "stroke:#4f46e5,stroke-width:2px"
HITL_EDGE = "stroke:#d9820b,stroke-width:2px"


def _is_edge(line: str) -> bool:
    return line.startswith("\t") and ("-->" in line or "-.->" in line or ".->" in line)


def mermaid(graph: CompiledStateGraph) -> str:
    """Diagrama del grafo compilado, con colores por rol y leyenda de líneas.

    El README lo incluye y una prueba verifica que coincida. Línea continua: transición fija;
    línea punteada: transición condicional (la decide una función al ejecutar).
    """
    lines = graph.get_graph().draw_mermaid().strip().splitlines()
    last_edge = max(i for i, line in enumerate(lines) if _is_edge(line))
    edges = [line for line in lines if _is_edge(line)]

    extra = ["\tsubgraph legend[Leyenda]", "\t\tdirection TB"]
    extra += [f'\t\tkey_{role}("{label}"):::{role}' for role, label in ROLE_LEGEND.items()]
    extra += [
        "\t\tf1[ ] -->|transición fija| f2[ ]",
        "\t\tc1[ ] -.->|transición condicional| c2[ ]",
        "\tend",
    ]
    styles = []
    for index, line in enumerate(edges):
        hitl = any(node in line for node in ("propose_action", "approval", "execute_action"))
        conditional = "-." in line
        styles.append(
            f"\tlinkStyle {index} "
            + (HITL_EDGE if hitl else CONDITIONAL_EDGE if conditional else FIXED_EDGE)
        )
    styles.append(f"\tlinkStyle {len(edges)} {FIXED_EDGE}")
    styles.append(f"\tlinkStyle {len(edges) + 1} {CONDITIONAL_EDGE}")
    classes = [f"\tclassDef {role} {style}" for role, style in ROLE_STYLES.items()]
    classes += [f"\tclass {node} {role};" for node, role in ROLES.items()]
    classes.append("\tstyle legend fill:transparent,stroke:#9aa1c4,stroke-dasharray: 4 4")
    classes.append("\tstyle f1 fill:transparent,stroke:transparent")
    classes.append("\tstyle f2 fill:transparent,stroke:transparent")
    classes.append("\tstyle c1 fill:transparent,stroke:transparent")
    classes.append("\tstyle c2 fill:transparent,stroke:transparent")

    out = lines[: last_edge + 1] + extra + styles + lines[last_edge + 1 :] + classes
    return "\n".join(out)
