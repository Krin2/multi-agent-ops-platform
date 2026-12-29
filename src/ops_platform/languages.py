"""Idiomas de salida y textos que genera el sistema (no el modelo).

Lo que el usuario lee en su idioma tiene dos orígenes: lo que redacta el modelo, al que se le
indica el idioma en el prompt, y los textos fijos del sistema (advertencias, notas de la orden,
errores del worker), que salen de este catálogo.

Para añadir un idioma: una entrada en `LANGUAGES` y una traducción por clave en `MESSAGES`.
Si a un idioma le falta una clave, se usa el texto en español en lugar de fallar.
"""

from __future__ import annotations

DEFAULT_LANGUAGE = "es"

# código -> nombre del idioma escrito en ese mismo idioma (se inserta en los prompts)
LANGUAGES: dict[str, str] = {"es": "español", "en": "English"}

MESSAGES: dict[str, dict[str, str]] = {
    "steps_limit": {
        "es": "Se alcanzó el límite de {n} pasos.",
        "en": "The limit of {n} steps was reached.",
    },
    "revisions_exhausted": {
        "es": "El agente {agent} agotó sus {n} revisiones.",
        "en": "The {agent} agent used up its {n} revisions.",
    },
    "warnings_header": {"es": "Advertencias", "en": "Warnings"},
    "validation_failed": {
        "es": "Respuesta entregada sin superar la validación: {problems}.",
        "en": "Answer delivered without passing validation: {problems}.",
    },
    "validation_rejected": {
        "es": "La validación rechazó la respuesta: {problems}.",
        "en": "Validation rejected the answer: {problems}.",
    },
    "no_source": {"es": "no cita ninguna fuente", "en": "it cites no source"},
    "unknown_sources": {
        "es": "cita fuentes que nadie consultó: {sources}",
        "en": "it cites sources nobody consulted: {sources}",
    },
    "unsupported_numbers": {
        "es": "cifras sin respaldo en las herramientas: {numbers}",
        "en": "figures not backed by the tools: {numbers}",
    },
    "contradiction": {
        "es": "se contradice: dice que faltan datos de «{topic}» pero usa fuentes que los "
        "aportan ({sources}); corrige o quita lo que no es cierto",
        "en": "it contradicts itself: it says data on '{topic}' is missing but uses sources that "
        "provide it ({sources}); fix or remove what is not true",
    },
    "order_critical_reason": {
        "es": "Compra al proveedor por {total} USD: efecto secundario con costo.",
        "en": "Purchase from the supplier for {total} USD: a side effect with a cost.",
    },
    "order_question": {
        "es": "¿Apruebas ejecutar esta orden de reposición?",
        "en": "Do you approve issuing this restock order?",
    },
    "order_not_created": {
        "es": "No se generó la orden de reposición: no se pudo identificar un producto "
        "y una cantidad válidos.",
        "en": "The restock order was not created: a valid product and quantity "
        "could not be identified.",
    },
    "approval_invalid": {
        "es": "Respuesta de aprobación inválida.",
        "en": "Invalid approval response.",
    },
    "order_rejected": {
        "es": "Orden de reposición rechazada por el aprobador; no se ejecutó ninguna acción.",
        "en": "Restock order rejected by the approver; no action was taken.",
    },
    "order_rejected_reason": {"es": "Motivo: {comment}", "en": "Reason: {comment}"},
    "order_issued": {
        "es": "Orden {order_id} emitida: {quantity} unidades de {product} por {total} USD "
        "(aprobada).",
        "en": "Order {order_id} issued: {quantity} units of {product} for {total} USD (approved).",
    },
    "worker_stopped": {
        "es": "Worker detenido durante el job.",
        "en": "The worker was stopped during the job.",
    },
    "timeout": {"es": "Tiempo excedido ({seconds} s).", "en": "Timed out ({seconds} s)."},
    "reindex_query": {
        "es": "Reindexar la base de conocimiento",
        "en": "Reindex the knowledge base",
    },
    "reindex_summary": {
        "es": "Indexados {chunks} fragmentos de {documents} documentos.",
        "en": "Indexed {chunks} chunks from {documents} documents.",
    },
    "reindex_failed_stores": {
        "es": "Almacenes con error: {stores}.",
        "en": "Stores with errors: {stores}.",
    },
}


def normalize(language: str | None) -> str:
    """Código de idioma soportado; si no lo es, el idioma por defecto."""
    return language if language in LANGUAGES else DEFAULT_LANGUAGE


def language_name(language: str | None) -> str:
    return LANGUAGES[normalize(language)]


def msg(key: str, language: str | None = DEFAULT_LANGUAGE, **values: object) -> str:
    """Texto del sistema en el idioma pedido (español si falta la traducción)."""
    options = MESSAGES[key]
    return options.get(normalize(language), options[DEFAULT_LANGUAGE]).format(**values)


def language_instruction(language: str | None) -> str:
    """Línea para los prompts: el idioma en el que se escribe lo que lee el usuario."""
    name = language_name(language)
    return (
        f"Idioma de salida: escribe todo en {name}. Los datos de la base pueden estar en español: "
        "tradúcelos, pero conserva tal cual los ids de documentos entre corchetes, las cifras y "
        "los nombres de producto."
    )
