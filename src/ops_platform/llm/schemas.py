"""Contratos de datos de la capa LLM: parámetros de entrada y metadatos del resultado."""

from __future__ import annotations

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ops_platform.llm.exceptions import LLMValidationError

# Mensajes específicos por campo. "range" cubre los límites (ge/gt/le/lt) y "type" los demás.
FIELD_MESSAGES: dict[str, dict[str, str]] = {
    "prompt": {
        "empty": "El prompt no puede estar vacío.",
        "type": "El prompt es obligatorio y debe ser texto (recibido: {value!r}).",
    },
    "system_prompt": {"type": "El system prompt debe ser texto (recibido: {value!r})."},
    "temperature": {
        "range": "temperature debe estar entre 0 y 2 (recibido: {value!r}).",
        "type": "temperature debe ser un número, por ejemplo 0.7 (recibido: {value!r}).",
    },
    "max_tokens": {
        "range": "max_tokens debe estar entre 1 y 4096 (recibido: {value!r}).",
        "type": "max_tokens debe ser un número entero, por ejemplo 256 (recibido: {value!r}).",
    },
    "top_p": {
        "range": "top_p debe ser mayor que 0 y como máximo 1 (recibido: {value!r}).",
        "type": "top_p debe ser un número, por ejemplo 0.9 (recibido: {value!r}).",
    },
}
RANGE_ERROR_TYPES = {"greater_than", "greater_than_equal", "less_than", "less_than_equal"}


def describe_validation_error(error: ValidationError) -> list[str]:
    """Traduce cada problema de pydantic a un mensaje específico."""
    messages = []
    for issue in error.errors():
        field = str(issue["loc"][0]) if issue["loc"] else "valor"
        if issue["type"] == "string_too_short":
            kind = "empty"
        elif issue["type"] in RANGE_ERROR_TYPES:
            kind = "range"
        else:
            kind = "type"
        template = FIELD_MESSAGES.get(field, {}).get(kind)
        if template is None:  # caso no previsto: mensaje genérico con el detalle de pydantic
            messages.append(f"{field}: {issue['msg']}.")
        else:
            messages.append(template.format(value=issue.get("input")))
    return messages


class GenerationParams(BaseModel):
    """Parámetros validados de una consulta al modelo."""

    model_config = ConfigDict(str_strip_whitespace=True)

    prompt: str = Field(min_length=1, description="Texto de la consulta")
    system_prompt: str | None = Field(default=None, description="Instrucción de sistema")
    # None = no se envía y rige el valor por defecto del modelo (algunos no admiten otro).
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int = Field(default=512, gt=0, le=4096)
    top_p: float | None = Field(default=None, gt=0.0, le=1.0)

    @classmethod
    def validated(cls, **data: object) -> Self:
        """Como el constructor, pero lanza `LLMValidationError` con mensajes específicos."""
        try:
            return cls(**data)
        except ValidationError as error:
            raise LLMValidationError(describe_validation_error(error)) from error


class CallInfo(BaseModel):
    """Cómo se atendió una consulta: qué proveedor respondió y cuántos intentos hicieron falta."""

    provider: str | None = None
    attempts: int = 0
    fallback_used: bool = False
    failures: list[str] = Field(default_factory=list, description="Errores de intentos fallidos")


class GenerationResult(BaseModel):
    text: str
    info: CallInfo
