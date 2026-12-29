"""Human-in-the-loop: una orden de reposición es una acción crítica y exige aprobación humana.

Flujo: `validator` (respuesta aprobada) → `propose_action` → `approval` → `execute_action`.

- `propose_action` solo corre si la persona pidió *ejecutar* una orden (no una recomendación). El
  modelo propone producto y cantidad; el costo se calcula en código con los datos de la base.
- `approval` llama a `interrupt()`: el grafo se detiene, el checkpoint queda en Redis y el worker
  marca el job como WAITING_APPROVAL. Se reanuda con `Command(resume=...)`, que llega por
  `POST /tasks/{id}/approve` y solo lo puede enviar un administrador.
- `execute_action` es el único nodo con efecto secundario y va separado de `approval` a propósito:
  al reanudar, LangGraph vuelve a ejecutar el nodo interrumpido desde el principio, y el efecto
  no debe repetirse.
"""

from __future__ import annotations

import logging
import re
import uuid

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from ops_platform.agents.base import conversation_context, user_query
from ops_platform.agents.models import AgentModels
from ops_platform.agents.state import OrchestratorState
from ops_platform.errors import OpsPlatformError
from ops_platform.languages import language_instruction, msg
from ops_platform.tools.knowledge import Retriever

logger = logging.getLogger(__name__)

MAX_ORDER_UNITS = 5000

ACTION_REQUEST = re.compile(
    r"\b(?:gener|cre|emit|ejecut|realiz|registr|lanz|solicit|hag|hac|haz|pid|ped)\w*\b"
    r"[^.?!]{0,40}\b(?:orden|pedido)\b"
    r"|\b(?:repón|repone|ordena|ordená|compra)\b"
    r"|\b(?:creat|generat|issu|plac|mak|submit|rais|execut|request|open)\w*\b"
    r"[^.?!]{0,40}\b(?:order|purchase)\b"
    r"|\b(?:restock|reorder)\b[^.?!]{0,20}\b(?:now|please)\b",
    re.IGNORECASE,
)
UNIT_COST = re.compile(r"costo de compra:\s*(\d+(?:[.,]\d+)?)", re.IGNORECASE)
LEAD_DAYS = re.compile(r"plazo de reposici\w+ del proveedor:\s*(\d+)", re.IGNORECASE)

PROMPT = """Preparas una orden de reposición de stock para una tienda.
Usa la solicitud del usuario y el análisis para elegir el producto exacto (tal como figura en la base: por ejemplo "Cafetera Aroma X") y la cantidad de unidades a pedir.
Si la solicitud indica una cantidad, úsala; si no, propón una cantidad razonable según el análisis.
Explica en una frase el motivo."""


class OrderProposal(BaseModel):
    """Orden de reposición propuesta por el modelo (todavía sin validar)."""

    product: str = Field(description="Nombre exacto del producto")
    quantity: int = Field(description="Unidades a pedir al proveedor")
    rationale: str = Field(description="Motivo, en una frase")


def requests_action(query: str) -> bool:
    """¿Se pide ejecutar una orden (y no solo una recomendación)?"""
    return bool(ACTION_REQUEST.search(query))


async def stock_record(retriever: Retriever, product: str):
    """Fragmento de stock de ese producto, o None si no existe."""
    try:
        result = await retriever.search(f"stock costos {product}", where={"category": "stock"})
    except OpsPlatformError:
        return None
    wanted = _normalize(product)
    named = [(_normalize(str(c.metadata.get("product", ""))), c) for c in result.chunks]
    for name, chunk in named:
        if name and name == wanted:
            return chunk
    # El modelo a veces abrevia ("Aroma X" por "Cafetera Aroma X"): se acepta si identifica
    # a un único producto de la base. Con dos candidatos distintos no se adivina.
    partial = {
        name: chunk
        for name, chunk in named
        if name and wanted and (wanted in name or name in wanted)
    }
    if len(partial) == 1:
        return next(iter(partial.values()))
    # Texto libre (la propia solicitud): vale si nombra, con al menos dos palabras seguidas, a un
    # único producto ("Aroma X" dentro de "…las ventas de la Aroma X…").
    mentioned = {name: chunk for name, chunk in named if name and _mentions(wanted, name.split())}
    return next(iter(mentioned.values())) if len(mentioned) == 1 else None


def _mentions(text: str, words: list[str]) -> bool:
    grams = (" ".join(words[i:j]) for i in range(len(words)) for j in range(i + 2, len(words) + 1))
    return any(re.search(rf"\b{re.escape(g)}\b", text) for g in grams)


def _normalize(name: str) -> str:
    return " ".join(name.lower().split())


def explicit_quantity(query: str) -> int | None:
    """Cantidad de unidades que la persona escribió ("100 unidades"), si hay una sola."""
    found = {
        int(re.sub(r"[.,]", "", m.group(1)))
        for m in re.finditer(r"(\d[\d.,]*)\s*(?:unidades|unid\b|units?)", query, re.IGNORECASE)
    }
    return found.pop() if len(found) == 1 else None


async def build_proposal(
    retriever: Retriever, product: str, quantity: int, rationale: str, language: str | None = None
) -> dict | None:
    """Propuesta validada en código: producto real, cantidad acotada y costo calculado."""
    record = await stock_record(retriever, product)
    if record is None or not 1 <= quantity <= MAX_ORDER_UNITS:
        return None
    cost, lead = UNIT_COST.search(record.text), LEAD_DAYS.search(record.text)
    if cost is None:
        return None
    unit_cost = float(cost.group(1).replace(",", "."))
    total = round(unit_cost * quantity, 2)
    return {
        "action": "crear_orden_reposicion",
        "product": str(record.metadata["product"]),
        "quantity": quantity,
        "unit_cost_usd": unit_cost,
        "total_cost_usd": total,
        "supplier_lead_days": int(lead.group(1)) if lead else None,
        "rationale": rationale,
        "source": str(record.metadata.get("record_id") or record.id),
        "critical_reason": msg("order_critical_reason", language, total=f"{total:,.2f}"),
    }


def make_propose_node(models: AgentModels, retriever: Retriever):
    proposer = models.structured(OrderProposal)

    async def propose_action(state: OrchestratorState) -> dict:
        analysis = [c["output"] for c in state["contributions"] if c["agent"] == "analyst"]
        previous = conversation_context(state)
        context = (
            (f"Conversación previa:\n{previous}\n\n" if previous else "")
            + f"Solicitud del usuario: {user_query(state)}\n\n"
            f"Análisis:\n{analysis[-1] if analysis else '(sin análisis)'}\n\n"
            f"Respuesta entregada:\n{state['final_answer']}"
        )
        lang = state.get("language")
        prompt = f"{PROMPT}\n{language_instruction(lang)} Aplica el idioma solo al motivo."
        draft = await proposer.ainvoke([SystemMessage(prompt), HumanMessage(context)])
        query = user_query(state)
        # Una cantidad escrita por la persona manda sobre la que infiere el modelo.
        quantity = explicit_quantity(query) or draft.quantity
        proposal = await build_proposal(retriever, draft.product, quantity, draft.rationale, lang)
        if (
            proposal is None
        ):  # el nombre del modelo no resolvió: se busca el producto en la consulta
            proposal = await build_proposal(retriever, query, quantity, draft.rationale, lang)
        if proposal is None:
            logger.warning(
                "Orden no generada",
                extra={"product": draft.product[:80], "quantity": quantity},
            )
            note = "\n\n" + msg("order_not_created", lang)
            return {"proposal": None, "final_answer": state["final_answer"] + note}
        return {"proposal": proposal}

    return propose_action


def approval(state: OrchestratorState) -> dict:
    """Pausa obligatoria: no sigue hasta recibir la decisión humana."""
    lang = state.get("language")
    decision = interrupt(
        {
            "type": "approval_required",
            "reason": state["proposal"]["critical_reason"],
            "proposal": state["proposal"],
            "question": msg("order_question", lang),
        }
    )
    if not isinstance(decision, dict):
        decision = {"approved": False, "comment": msg("approval_invalid", lang)}
    return {
        "approval": {
            "approved": decision.get("approved") is True,
            "comment": str(decision.get("comment", "")),
        }
    }


def execute_action(state: OrchestratorState) -> dict:
    """Efecto secundario (simulado): emite la orden. Solo emite si hubo aprobación."""
    lang = state.get("language")
    comment = state["approval"]["comment"]
    if not state["approval"]["approved"]:
        note = "\n\n" + msg("order_rejected", lang)
        if comment:
            note += " " + msg("order_rejected_reason", lang, comment=comment)
        return {"final_answer": state["final_answer"] + note, "messages": [AIMessage(note.strip())]}
    proposal = state["proposal"]
    order = {**proposal, "order_id": f"OC-{uuid.uuid4().hex[:8].upper()}", "status": "EMITIDA"}
    note = "\n\n" + msg(
        "order_issued",
        lang,
        order_id=order["order_id"],
        quantity=order["quantity"],
        product=order["product"],
        total=f"{order['total_cost_usd']:,.2f}",
    )
    return {
        "order": order,
        "final_answer": state["final_answer"] + note,
        "messages": [AIMessage(note.strip())],
    }


def route_after_validator(state: OrchestratorState) -> str:
    """Respuesta lista: fin, o acción crítica si se pidió ejecutar una orden."""
    if not state["task_completed"]:
        return "supervisor"
    return "propose_action" if requests_action(user_query(state)) else "__end__"


def route_after_proposal(state: OrchestratorState) -> str:
    return "approval" if state["proposal"] else "__end__"
