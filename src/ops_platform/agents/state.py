"""Estado compartido del grafo.

Cada especialista agrega un `Contribution` a `contributions`, así queda registrado
quién aportó qué. Los campos con reducer (`accumulate`) acumulan; el resto se
reemplaza en cada actualización.
"""

from typing import Annotated, Literal

from langchain_core.messages import HumanMessage
from langgraph.graph import MessagesState
from typing_extensions import TypedDict

from ops_platform.languages import DEFAULT_LANGUAGE, normalize

AgentName = Literal["research", "analyst", "synthesizer"]
Route = Literal["research", "analyst", "synthesize"]
Status = Literal["ok", "needs_data", "error"]


RESET = "__reset__"


def accumulate(left: list, right: list) -> list:
    """Reducer de listas que acumulan dentro de una consulta y se vacían al empezar otra.

    En una conversación el checkpointer conserva el estado entre consultas; sin esto, los aportes
    de la pregunta anterior contarían como si fueran de la nueva. `initial_state` abre cada
    consulta con un marcador RESET que descarta lo acumulado.
    """
    if right and (
        right[0] == RESET or (isinstance(right[0], dict) and right[0].get("agent") == RESET)
    ):
        return list(right[1:])
    return [*left, *right]


class Contribution(TypedDict):
    """Aporte de un agente."""

    agent: AgentName
    step: int
    instruction: str
    output: str
    sources: list[str]
    tool_calls: list[str]
    tool_results: list[str]  # evidencia para validar las cifras de la respuesta final
    status: Status


class OrchestratorState(MessagesState):
    """Estado del orquestador. `messages` viene de `MessagesState`."""

    next_agent: Route
    instruction: str
    contributions: Annotated[list[Contribution], accumulate]
    feedback: str
    step_count: int
    revisions: dict[str, int]
    warnings: Annotated[list[str], accumulate]
    final_answer: str
    task_completed: bool
    proposal: dict | None  # acción crítica propuesta (orden de reposición)
    approval: dict | None  # decisión humana: {"approved": bool, "comment": str}
    order: dict | None  # orden ejecutada tras la aprobación
    language: str  # idioma de lo que lee el usuario (código de `ops_platform.languages`)


def initial_state(query: str, language: str = DEFAULT_LANGUAGE) -> OrchestratorState:
    """Estado de partida para una solicitud del usuario."""
    return {
        "language": normalize(language),
        "messages": [HumanMessage(query)],
        "next_agent": "research",
        "instruction": "",
        "contributions": [{"agent": RESET}],  # type: ignore[list-item]
        "feedback": "",
        "step_count": 0,
        "revisions": {},
        "warnings": [RESET],
        "final_answer": "",
        "task_completed": False,
        "proposal": None,
        "approval": None,
        "order": None,
    }


def contributions_from(state: OrchestratorState, agent: AgentName) -> list[Contribution]:
    """Aportes de un agente, en el orden en que llegaron."""
    return [c for c in state["contributions"] if c["agent"] == agent]
