"""Resiliencia para cadenas LCEL: reintentos y respaldo.

Se reintentan los errores que un nuevo intento puede resolver: salida inválida del modelo (JSON mal
formado o datos que no cumplen el esquema) y fallos transitorios del proveedor (límite de tasa,
red, 5xx). Un error de autenticación fallaría igual, así que no se reintenta; sí activa el respaldo.
"""

from __future__ import annotations

import anthropic
import openai
from langchain_core.exceptions import OutputParserException
from langchain_core.runnables import Runnable
from pydantic import ValidationError

RETRYABLE_ERRORS: tuple[type[Exception], ...] = (
    OutputParserException,
    ValidationError,
    openai.RateLimitError,
    openai.APIConnectionError,
    openai.InternalServerError,
    anthropic.RateLimitError,
    anthropic.APIConnectionError,
    anthropic.InternalServerError,
)

# Tras agotar los intentos, pasa al respaldo también ante errores de proveedor no reintentables.
FALLBACK_ERRORS: tuple[type[Exception], ...] = (
    *RETRYABLE_ERRORS,
    openai.OpenAIError,
    anthropic.AnthropicError,
)


def with_resilience(
    primary: Runnable,
    fallback: Runnable | None = None,
    *,
    attempts: int = 3,
    jitter: bool = True,
) -> Runnable:
    """Reintenta `primary` hasta `attempts` veces y, si no alcanza, pasa a `fallback`.

    `jitter=False` quita la espera entre intentos (útil en pruebas).
    """
    retry = {
        "retry_if_exception_type": RETRYABLE_ERRORS,
        "stop_after_attempt": attempts,
        "wait_exponential_jitter": jitter,
    }
    chain = primary.with_retry(**retry)
    if fallback is not None:
        chain = chain.with_fallbacks(
            [fallback.with_retry(**retry)], exceptions_to_handle=FALLBACK_ERRORS
        )
    return chain
