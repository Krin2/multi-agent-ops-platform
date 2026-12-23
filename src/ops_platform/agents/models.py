"""Modelos de los agentes con reintentos y respaldo.

Un único punto decide cómo se llama al LLM: 3 intentos en el proveedor principal y, si no alcanza,
el respaldo (Anthropic) con el mismo número de intentos. Los agentes con herramientas lo aplican
como middleware de `create_agent`; los nodos de una sola llamada, como cadena LCEL.
"""

from __future__ import annotations

from langchain.agents.middleware import ModelFallbackMiddleware, ModelRetryMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import Runnable
from pydantic import BaseModel

from ops_platform.llm.chains import build_chat_models
from ops_platform.llm.resilience import RETRYABLE_ERRORS, with_resilience
from ops_platform.settings import Settings


class AgentModels:
    def __init__(
        self,
        primary: BaseChatModel,
        fallback: BaseChatModel | None = None,
        *,
        attempts: int = 3,
        retry_delay: float = 1.0,
    ) -> None:
        self.primary = primary
        self.fallback = fallback
        self.attempts = attempts
        self.retry_delay = retry_delay

    @classmethod
    def from_settings(cls, settings: Settings) -> AgentModels:
        primary, fallback = build_chat_models(settings)
        return cls(primary, fallback, attempts=settings.llm_max_attempts)

    def structured(self, schema: type[BaseModel]) -> Runnable:
        """Salida validada contra `schema`, con reintentos y respaldo."""
        fallback = self.fallback.with_structured_output(schema) if self.fallback else None
        return with_resilience(
            self.primary.with_structured_output(schema),
            fallback,
            attempts=self.attempts,
            jitter=self.retry_delay > 0,
        )

    def text(self) -> Runnable:
        """Texto libre, con reintentos y respaldo."""
        return with_resilience(
            self.primary, self.fallback, attempts=self.attempts, jitter=self.retry_delay > 0
        )

    def middleware(self) -> list:
        """Para `create_agent`. El respaldo envuelve al reintento: reintenta y luego cambia."""
        stack: list = []
        if self.fallback is not None:
            stack.append(ModelFallbackMiddleware(self.fallback))
        stack.append(
            ModelRetryMiddleware(
                max_retries=self.attempts - 1,
                retry_on=RETRYABLE_ERRORS,
                on_failure="error",
                initial_delay=self.retry_delay,
                jitter=self.retry_delay > 0,
            )
        )
        return stack
