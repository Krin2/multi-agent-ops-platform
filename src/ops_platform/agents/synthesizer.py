"""Sintetizador: redacta la respuesta final a partir de los aportes. Sin herramientas."""

from langchain_core.messages import HumanMessage, SystemMessage

from ops_platform.agents.base import conversation_context, user_query
from ops_platform.agents.models import AgentModels
from ops_platform.agents.state import OrchestratorState, contributions_from
from ops_platform.languages import language_instruction

PROMPT = """Redactas la respuesta final para el dueño de una tienda, en pocas líneas.

- Usa solo los aportes recibidos. Empieza por la conclusión.
- Cita los documentos entre corchetes con su `id` completo, tal como figura en las fuentes, por ejemplo [VEN-AROMA] o [policies/devoluciones-y-garantia]. Nunca lo abrevies.
- Copia las cifras tal como aparecen; no hagas cuentas ni escribas cifras nuevas.
- Si hay advertencias o datos faltantes, dilo con claridad.
- Texto plano, sin Markdown (nada de asteriscos ni encabezados).
- Si se pide ejecutar una orden, recomienda y describe la orden propuesta. No afirmes que falta aprobación ni que no se emitió: el sistema pide la aprobación humana después y agrega el resultado al final."""


def cited_sources(answer: str, state: OrchestratorState) -> list[str]:
    known = dict.fromkeys(s for c in state["contributions"] for s in c["sources"])
    return [s for s in known if f"[{s}]" in answer or s in answer]


def make_synthesizer_node(models: AgentModels):
    writer = models.text()

    async def synthesizer(state: OrchestratorState) -> dict:
        parts = []
        if previous := conversation_context(state):
            parts.append(f"Conversación previa (contexto, no la repitas):\n{previous}")
        parts.append(f"Solicitud del usuario: {user_query(state)}")
        for agent, title in (("research", "Investigación"), ("analyst", "Análisis")):
            found = contributions_from(state, agent)
            if found:
                sources = ", ".join(found[-1]["sources"]) or "ninguna"
                parts.append(f"{title} (fuentes: {sources}):\n{found[-1]['output']}")
        if state["warnings"]:
            parts.append("Advertencias: " + " ".join(state["warnings"]))
        previous = contributions_from(state, "synthesizer")
        if previous:
            parts.append(
                f"Tu borrador anterior fue rechazado: {state['feedback']}\n{previous[-1]['output']}"
            )
        prompt = f"{PROMPT}\n- {language_instruction(state.get('language'))}"
        reply = await writer.ainvoke([SystemMessage(prompt), HumanMessage("\n\n".join(parts))])
        answer = reply.text
        contribution = {
            "agent": "synthesizer",
            "step": state["step_count"],
            "instruction": state["instruction"],
            "output": answer,
            "sources": cited_sources(answer, state),
            "tool_calls": [],
            "tool_results": [],
            "status": "ok",
        }
        return {"contributions": [contribution]}

    return synthesizer
