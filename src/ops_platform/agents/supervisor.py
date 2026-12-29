"""Supervisor: revisa cada aporte con una rúbrica y decide quién sigue.

El modelo propone; las guardas en código tienen la última palabra, para que no se
pueda saltar un especialista ni entrar en un bucle.
"""

from collections import Counter

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from ops_platform.agents.base import conversation_context, user_query
from ops_platform.agents.models import AgentModels
from ops_platform.agents.state import Contribution, OrchestratorState, Route
from ops_platform.languages import msg
from ops_platform.settings import Settings

PROMPT = """Eres el Supervisor de un equipo de análisis de una tienda. Dada la conversación actual, decide quién debe intervenir ahora o si es momento de finalizar.

Especialistas:
- research: busca datos (ventas, stock, reseñas, políticas). No calcula.
- analyst: calcula y clasifica sentimiento sobre los datos encontrados. No busca. Sus herramientas: `calcular` (aritmética), `estadisticas` (solo series de números) y `analizar_sentimiento` (reseñas; devuelve etiquetas, conteos y porcentaje de positivas). No le exijas usar una herramienta concreta.
- synthesize: redacta la respuesta final. Es la única forma de terminar.

Cada aporte trae un `estado` que asigna el sistema, no el especialista: "ok" significa que sus herramientas devolvieron resultados y que citó fuentes; "needs_data", que declaró datos faltantes; "error", que no hay evidencia. No pidas a un especialista que verifique ni informe ese estado.

Rúbrica para aprobar el último aporte:
1. Su estado es "ok".
2. Cumple la instrucción que se le dio.
3. Toda cifra derivada salió de alguna de sus herramientas.
Antes de `synthesize`, además: todas las partes de la solicitud del usuario tienen respuesta.
Si la solicitud solo pide datos o políticas (nada que calcular ni clasificar), marca `analysis_needed` en false y pasa de research a synthesize sin analista. Si hay cualquier cálculo, comparación numérica, decisión con criterios o análisis de reseñas, déjalo en true.
Si el último aporte aprueba, avanza; no pidas repetirlo para confirmar o mejorar el formato.

No exijas datos que la solicitud no necesita. Las reseñas de la base son solo texto, sin fecha ni puntuación. Si un especialista ya buscó un dato y no existe, no insistas: continúa con lo disponible.
Si la validación rechaza la respuesta por una cifra accesoria, elige `synthesize` e indica que la quite; si la cifra es necesaria, pide a analyst que la calcule.

Si un aporte no aprueba, envíalo de nuevo a quien pueda corregirlo (si faltan datos, a research) con una instrucción que diga exactamente qué corregir. La instrucción debe ser concreta y entenderse sin ver esta conversación."""

DEFAULT_INSTRUCTIONS: dict[Route, str] = {
    "research": "Consigue todos los datos que pide la solicitud del usuario.",
    "analyst": "Haz los cálculos y el análisis de sentimiento que pide la solicitud del usuario.",
    "synthesize": "Redacta la respuesta final con los aportes disponibles.",
}


class Decision(BaseModel):
    """Decisión del Supervisor."""

    review: str = Field(description="Evaluación del último aporte según la rúbrica, en una frase")
    next_agent: Route
    analysis_needed: bool = Field(
        default=True,
        description=(
            "False si la solicitud solo pide datos o políticas que no requieren calcular ni "
            "clasificar sentimiento (el Analista se omite); True en cualquier otro caso"
        ),
    )
    instruction: str = Field(description="Instrucción concreta para el siguiente agente")


def apply_guards(
    contributions: list[Contribution],
    proposal: Route,
    step: int,
    settings: Settings,
    analysis_needed: bool = True,
    language: str | None = None,
) -> tuple[Route, str]:
    """Ruta definitiva y, si hubo que cortar por un límite, la advertencia."""
    calls = Counter(c["agent"] for c in contributions)
    latest = {c["agent"]: (i, c) for i, c in enumerate(contributions)}
    research_at, research = latest.get("research", (-1, None))
    analysis_at, analysis = latest.get("analyst", (-1, None))

    def available(agent: str) -> bool:
        return calls[agent] <= settings.max_revisions

    stale = analysis is None or research_at > analysis_at
    # Se buscó dos veces y el dato no está: insistir no lo va a crear.
    missing_confirmed = (
        calls["research"] >= 2
        and research["status"] == "needs_data"
        and analysis is not None
        and analysis["status"] == "needs_data"
    )
    route = proposal
    if research is None:
        route = "research"
    elif route == "analyst" and not research["tool_results"] and available("research"):
        route = "research"
    elif (
        route == "synthesize"
        and not analysis_needed
        and analysis is None
        and research["status"] == "ok"
    ):
        pass  # consulta de solo datos: la investigación basta, no hace falta el Analista
    elif route == "synthesize" and not missing_confirmed:
        if stale:
            route = "analyst"
        elif analysis["status"] != "ok":
            needs_data = analysis["status"] == "needs_data"
            route = "research" if needs_data and available("research") else "analyst"
        elif research["status"] != "ok" and available("research"):
            route = "research"

    if step >= settings.max_steps and route != "synthesize":
        return "synthesize", msg("steps_limit", language, n=settings.max_steps)
    if route != "synthesize" and not available(route):
        warning = msg("revisions_exhausted", language, agent=route, n=settings.max_revisions)
        if route == "research" and stale and available("analyst"):
            return "analyst", warning
        return "synthesize", warning
    return route, ""


def describe(state: OrchestratorState) -> str:
    """Contexto del Supervisor: la solicitud y el resumen de cada aporte, sin el historial."""
    lines = []
    if previous := conversation_context(state):
        lines += ["Conversación previa (solo como contexto de la solicitud actual):", previous, ""]
    lines += [f"Solicitud del usuario: {user_query(state)}", "", "Aportes:"]
    for c in state["contributions"]:
        tools = ", ".join(t.split("(")[0] for t in c["tool_calls"]) or "ninguna"
        lines.append(
            f"- paso {c['step']}, {c['agent']}, estado {c['status']}. "
            f"Instrucción: {c['instruction']}\n  Herramientas: {tools}. "
            f"Fuentes: {', '.join(c['sources']) or 'ninguna'}\n  Resultado: {c['output']}"
        )
    if not state["contributions"]:
        lines.append("(todavía ninguno)")
    if state["feedback"]:
        lines.append(f"\nÚltima observación: {state['feedback']}")
    return "\n".join(lines)


def make_supervisor_node(models: AgentModels, settings: Settings):
    decider = models.structured(Decision)

    async def supervisor(state: OrchestratorState) -> dict:
        step = state["step_count"] + 1
        if step >= settings.max_steps:  # sin consultar al modelo: hay que cerrar
            warning = msg("steps_limit", state.get("language"), n=settings.max_steps)
            return {
                "next_agent": "synthesize",
                "instruction": DEFAULT_INSTRUCTIONS["synthesize"],
                "step_count": step,
                "warnings": [warning],
            }
        decision = await decider.ainvoke([SystemMessage(PROMPT), HumanMessage(describe(state))])
        route, warning = apply_guards(
            state["contributions"],
            decision.next_agent,
            step,
            settings,
            decision.analysis_needed,
            state.get("language"),
        )
        instruction, review = decision.instruction, decision.review
        if route != decision.next_agent:
            review += f" [Guarda: se cambia {decision.next_agent} por {route}.]"
            instruction = DEFAULT_INSTRUCTIONS[route]
            if state["contributions"]:
                instruction += f"\nÚltimo resultado:\n{state['contributions'][-1]['output']}"
        calls = sum(c["agent"] == route for c in state["contributions"])
        update = {
            "next_agent": route,
            "instruction": instruction,
            "feedback": review,
            "step_count": step,
            "warnings": [warning] if warning else [],
        }
        if calls and route != "synthesize":
            update["revisions"] = {**state["revisions"], route: calls}
        return update

    return supervisor
