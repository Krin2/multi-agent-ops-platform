"""Contrato común de los proveedores de LLM."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

from ops_platform.llm.exceptions import (
    LLMAuthError,
    LLMConnectionError,
    LLMError,
    LLMRateLimitError,
    LLMServerError,
)
from ops_platform.llm.schemas import GenerationParams


class BaseLLMClient(ABC):
    """Todos los clientes se usan con `generate(params)`.

    Para sumar un proveedor: crear un archivo en `providers/`, heredar de esta clase, implementar
    `build_client` y `chat`, declarar los errores de su SDK y registrarlo en `llm.manager`.
    """

    name: str
    rate_limit_errors: tuple[type[Exception], ...]
    connection_errors: tuple[type[Exception], ...]
    auth_errors: tuple[type[Exception], ...]
    status_errors: tuple[type[Exception], ...]

    def __init__(self, api_key: str, model: str, timeout: float = 30.0):
        self.model = model
        self._client = self.build_client(api_key, timeout)

    @abstractmethod
    def build_client(self, api_key: str, timeout: float):
        """Crea el cliente asíncrono del SDK, sin reintentos propios (los gestiona el manager)."""

    @abstractmethod
    def chat(self, params: GenerationParams) -> AsyncIterator[str]:
        """Devuelve (async generator) los fragmentos de texto crudos del proveedor."""

    async def generate(self, params: GenerationParams) -> AsyncIterator[str]:
        """Genera la respuesta en streaming y traduce los errores del SDK a los propios.

        El orden de los `except` importa: de más a menos específico.
        """
        try:
            async for chunk in self.chat(params):
                yield chunk
        except self.rate_limit_errors as error:
            raise LLMRateLimitError(f"Límite de tasa excedido en {self.name}: {error}") from error
        except self.connection_errors as error:  # incluye timeouts
            raise LLMConnectionError(f"Error de red al contactar a {self.name}: {error}") from error
        except self.auth_errors as error:
            raise LLMAuthError(f"{self.name} rechazó la clave de acceso.") from error
        except self.status_errors as error:
            status = getattr(error, "status_code", 0)
            detail = f"Error de {self.name} (HTTP {status}): {getattr(error, 'message', error)}"
            raise (LLMServerError if status >= 500 else LLMError)(detail) from error
