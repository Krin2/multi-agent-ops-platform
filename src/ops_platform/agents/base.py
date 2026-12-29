"""Lo común a los especialistas: ejecutar el agente y convertir su traza en un aporte."""

import json

from langchain.agents import create_agent
from langchain.agents.structured_output import ToolStrategy
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.errors import GraphRecursionError
from pydantic import BaseModel, Field

from ops_platform.agents.models import AgentModels
from ops_platform.agents.state import AgentName, Contribution, OrchestratorState

AGENT_RECURSION_LIMIT = 20  # corta un especialista que no deja de llamar herramientas


class SpecialistReport(BaseModel):
    """Informe final de un especialista."""

    summary: str = Field(description="Hallazgos, con las cifras exactas")
    sources: list[str] = Field(description="`id` de los documentos usados")
    missing: str = Field(
        default="",
        description="Datos que faltan para cumplir la instrucción; vacío si no falta nada",
    )


def build_agent(models: AgentModels, tools: list[BaseTool], prompt: str):
    return create_agent(
        models.primary,
        tools,
        system_prompt=prompt,
        response_format=ToolStrategy(SpecialistReport),
        middleware=models.middleware(),
    )


def user_query(state: OrchestratorState) -> str:
    """Última solicitud del usuario."""
    return next(m.text for m in reversed(state["messages"]) if isinstance(m, HumanMessage))


def conversation_context(state: OrchestratorState, turns: int = 3, limit: int = 700) -> str:
    """Resumen de los turnos anteriores de la conversación (vacío si es la primera consulta).

    Con `conversation_id` el checkpointer conserva los mensajes; los agentes solo ven la consulta
    actual, así que este texto les da el contexto para entender «¿y si pido 200?».
    """
    messages = list(state["messages"])
    last_human = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=0)
    lines = []
    for message in messages[:last_human]:
        who = "Usuario" if isinstance(message, HumanMessage) else "Respuesta"
        if message.text.strip():
            lines.append(f"{who}: {message.text.strip()[:limit]}")
    return "\n".join(lines[-turns * 2 :])


def document_ids(tool_results: list[str]) -> list[str]:
    """`id` de los documentos presentes en resultados JSON de búsqueda."""
    ids: dict[str, None] = {}
    for result in tool_results:
        try:
            data = json.loads(result)
        except json.JSONDecodeError:
            continue
        if isinstance(data, list):
            ids.update({d["id"]: None for d in data if isinstance(d, dict) and "id" in d})
    return list(ids)


async def run_specialist(
    agent,
    name: AgentName,
    state: OrchestratorState,
    task: str,
    known_ids: list[str],
    previous_results: list[str] | None = None,
) -> Contribution:
    """Ejecuta el agente con `task` como único mensaje: no recibe el historial del grafo.

    Las fuentes se aceptan solo si salen de sus herramientas o de `known_ids`,
    para que el modelo no pueda inventarlas. `previous_results` son resultados de
    herramientas de un intento anterior, que siguen valiendo como evidencia.
    """
    contribution: Contribution = {
        "agent": name,
        "step": state["step_count"],
        "instruction": state["instruction"],
        "output": "",
        "sources": [],
        "tool_calls": [],
        "tool_results": list(previous_results or []),
        "status": "error",
    }
    try:
        result = await agent.ainvoke(
            {"messages": [HumanMessage(task)]}, {"recursion_limit": AGENT_RECURSION_LIMIT}
        )
    except GraphRecursionError:
        contribution["output"] = "El agente agotó sus pasos sin entregar un informe."
        return contribution

    report_tool = SpecialistReport.__name__
    for message in result["messages"]:
        if isinstance(message, AIMessage):
            contribution["tool_calls"] += [
                f"{c['name']}({json.dumps(c['args'], ensure_ascii=False)})"
                for c in message.tool_calls
                if c["name"] != report_tool
            ]
        elif isinstance(message, ToolMessage) and message.name != report_tool:
            if not message.text.startswith(("ERROR", "SIN_RESULTADOS")):
                contribution["tool_results"].append(message.text)

    report: SpecialistReport | None = result.get("structured_response")
    if report is None:
        said = result["messages"][-1].text[:500]
        contribution["output"] = f"El agente no entregó un informe. Último mensaje: {said}"
        return contribution

    valid = set(known_ids) | set(document_ids(contribution["tool_results"]))
    contribution["sources"] = [s for s in report.sources if s in valid]
    contribution["output"] = report.summary
    if report.missing.strip():
        contribution["output"] += f"\nFALTA: {report.missing.strip()}"
        contribution["status"] = "needs_data"
    elif contribution["tool_results"] and contribution["sources"]:
        contribution["status"] = "ok"
    else:
        contribution["output"] += "\nSin evidencia: faltan resultados de herramientas o fuentes."
    return contribution
