"""Jerarquía de excepciones del sistema.

Cada capa lanza una excepción propia, que la API traduce a un código estable (`code`) para que
la interfaz muestre el mensaje en el idioma elegido.
"""


class OpsPlatformError(Exception):
    """Base de los errores del sistema."""

    code = "internal_error"


class ConfigurationError(OpsPlatformError):
    """Falta o es inválida una variable de entorno."""

    code = "configuration_error"


class ProviderUnavailableError(OpsPlatformError):
    """Un proveedor externo (LLM, base vectorial) no respondió tras agotar los intentos."""

    code = "provider_unavailable"


class AuthenticationError(OpsPlatformError):
    """Credenciales inválidas o token vencido."""

    code = "authentication_failed"


class PermissionDeniedError(OpsPlatformError):
    """El rol del usuario no permite la operación."""

    code = "permission_denied"
