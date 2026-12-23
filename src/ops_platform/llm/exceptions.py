"""Excepciones de la capa LLM.

Se distinguen los errores transitorios (vale la pena reintentar) de los que no lo son
(un reintento fallaría igual). `LLMManager` y las cadenas usan `TRANSIENT_ERRORS` para decidir.
"""

from ops_platform.errors import OpsPlatformError


class LLMError(OpsPlatformError):
    """Error controlado de la capa LLM."""

    code = "llm_error"


class LLMConfigError(LLMError):
    """Configuración inválida o incompleta (p. ej. falta la clave del proveedor)."""

    code = "configuration_error"


class LLMValidationError(LLMError):
    """Parámetros de entrada inválidos; `messages` tiene un mensaje por cada problema."""

    code = "invalid_request"

    def __init__(self, messages: list[str]):
        self.messages = messages
        super().__init__("Parámetros inválidos: " + " ".join(messages))


class LLMAuthError(LLMError):
    """El proveedor rechazó la clave. No es transitorio."""

    code = "llm_auth_error"


class LLMRateLimitError(LLMError):
    """El proveedor rechazó la solicitud por límite de tasa. Transitorio."""

    code = "llm_rate_limited"


class LLMConnectionError(LLMError):
    """Fallo de red o timeout al contactar al proveedor. Transitorio."""

    code = "llm_connection_error"


class LLMServerError(LLMError):
    """El proveedor respondió con un error 5xx. Transitorio."""

    code = "llm_server_error"


TRANSIENT_ERRORS: tuple[type[LLMError], ...] = (
    LLMRateLimitError,
    LLMConnectionError,
    LLMServerError,
)
