"""Cadenas LCEL con salida estructurada y validada por Pydantic."""

from __future__ import annotations

from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from ops_platform.llm.resilience import with_resilience
from ops_platform.settings import Settings


def build_chat_models(settings: Settings) -> tuple[BaseChatModel, BaseChatModel | None]:
    """Modelo principal (OpenAI) y de respaldo (Anthropic, si está habilitado).

    `max_retries=0`: los reintentos los gobierna `with_resilience`, para que `LLM_MAX_ATTEMPTS`
    sea el número real de intentos y no se multiplique con los del SDK.
    """
    settings.require("openai_api_key", "openai_model")
    primary = ChatOpenAI(
        model=settings.openai_model,
        api_key=settings.openai_api_key,
        temperature=settings.llm_temperature,
        timeout=settings.llm_timeout_seconds,
        max_retries=0,
    )
    fallback = None
    if settings.fallback_llm_enabled:
        fallback = ChatAnthropic(
            model=settings.anthropic_model,
            api_key=settings.anthropic_api_key,
            temperature=settings.llm_temperature,
            timeout=settings.llm_timeout_seconds,
            max_retries=0,
        )
    return primary, fallback


def build_structured_chain(
    schema: type[BaseModel],
    prompt: ChatPromptTemplate,
    settings: Settings,
    *,
    models: tuple[BaseChatModel, BaseChatModel | None] | None = None,
    jitter: bool = True,
) -> Runnable:
    """`prompt | modelo.with_structured_output(schema)` con reintentos y respaldo.

    La salida es una instancia validada de `schema`. Si los datos no cumplen el esquema, el intento
    se repite; tras `LLM_MAX_ATTEMPTS` fallos pasa a Anthropic, con el mismo número de intentos.
    `models` permite inyectar modelos propios (pruebas).
    """
    primary_model, fallback_model = models or build_chat_models(settings)
    primary = prompt | primary_model.with_structured_output(schema)
    fallback = prompt | fallback_model.with_structured_output(schema) if fallback_model else None
    return with_resilience(primary, fallback, attempts=settings.llm_max_attempts, jitter=jitter)
