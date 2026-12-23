"""LLMManager: consulta con streaming, reintentos y respaldo entre proveedores.

Política:

1. Cada proveedor se intenta hasta `max_attempts` veces, con espera creciente, ante errores
   transitorios (límite de tasa, red, 5xx).
2. Un error no transitorio (clave rechazada) salta directo al siguiente proveedor.
3. Agotado un proveedor, se pasa al siguiente de la cadena (OpenAI → Anthropic).
4. Si ya se entregó algún fragmento, un fallo se propaga tal cual: reintentar duplicaría texto.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence

from ops_platform.errors import ProviderUnavailableError
from ops_platform.llm.exceptions import TRANSIENT_ERRORS, LLMAuthError, LLMError
from ops_platform.llm.providers import AnthropicClient, BaseLLMClient, OpenAIClient
from ops_platform.llm.schemas import CallInfo, GenerationParams, GenerationResult
from ops_platform.settings import Settings

logger = logging.getLogger(__name__)


class LLMManager:
    def __init__(
        self,
        clients: Sequence[BaseLLMClient],
        *,
        max_attempts: int = 3,
        base_delay: float = 0.5,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        if not clients:
            raise ValueError("Se necesita al menos un proveedor.")
        self.clients = list(clients)
        self.max_attempts = max_attempts
        self.base_delay = base_delay
        self._sleep = sleep

    @classmethod
    def from_settings(cls, settings: Settings) -> LLMManager:
        """Principal OpenAI; Anthropic como respaldo si está en la cadena y configurado."""
        settings.require("openai_api_key", "openai_model")
        timeout = settings.llm_timeout_seconds
        clients: list[BaseLLMClient] = [
            OpenAIClient(settings.openai_api_key.get_secret_value(), settings.openai_model, timeout)
        ]
        if settings.fallback_llm_enabled:
            clients.append(
                AnthropicClient(
                    settings.anthropic_api_key.get_secret_value(),
                    settings.anthropic_model,
                    timeout,
                )
            )
        elif settings.llm_fallback_chain:
            logger.warning(
                "Respaldo de LLM desactivado: faltan ANTHROPIC_API_KEY o ANTHROPIC_MODEL"
            )
        return cls(clients, max_attempts=settings.llm_max_attempts)

    async def stream(
        self, params: GenerationParams, info: CallInfo | None = None
    ) -> AsyncIterator[str]:
        """Fragmentos de texto. Si se pasa `info`, se completa con el detalle de la llamada."""
        info = info if info is not None else CallInfo()
        last_error: LLMError | None = None

        for index, client in enumerate(self.clients):
            for attempt in range(1, self.max_attempts + 1):
                info.attempts += 1
                started = False
                try:
                    async for chunk in client.generate(params):
                        started = True
                        yield chunk
                except LLMError as error:
                    if started:
                        raise  # ya se entregó texto: reintentar lo duplicaría
                    last_error = error
                    detail = "" if isinstance(error, LLMAuthError) else f": {str(error)[:200]}"
                    info.failures.append(f"{client.name}: {type(error).__name__}{detail}")
                    logger.warning(
                        "Fallo del proveedor %s",
                        client.name,
                        extra={"attempt": attempt, "error": type(error).__name__},
                    )
                    if not isinstance(error, TRANSIENT_ERRORS):
                        break  # un reintento fallaría igual: siguiente proveedor
                    if attempt < self.max_attempts:
                        await self._sleep(self.base_delay * 2 ** (attempt - 1))
                else:
                    info.provider = client.name
                    info.fallback_used = index > 0
                    if info.fallback_used:
                        logger.warning("Respuesta servida por el respaldo %s", client.name)
                    return

        raise ProviderUnavailableError(
            "Ningún proveedor de LLM respondió: " + "; ".join(info.failures)
        ) from last_error

    async def complete(self, params: GenerationParams) -> GenerationResult:
        """Respuesta completa y detalle de cómo se atendió."""
        info = CallInfo()
        text = "".join([chunk async for chunk in self.stream(params, info)])
        return GenerationResult(text=text, info=info)
