"""Contratos de la API: todo lo que entra y sale pasa por estos modelos."""

from pydantic import BaseModel, Field, field_validator

from ops_platform.infra import Status
from ops_platform.languages import DEFAULT_LANGUAGE, LANGUAGES


def _supported(code: str) -> str:
    if code not in LANGUAGES:
        raise ValueError(f"Idioma no soportado: {code}. Disponibles: {', '.join(LANGUAGES)}.")
    return code


class TaskRequest(BaseModel):
    query: str = Field(
        min_length=3, max_length=2000, description="Solicitud para el sistema multi-agente"
    )
    language: str = Field(
        default=DEFAULT_LANGUAGE,
        description="Idioma de la respuesta y de los textos del sistema (es, en)",
    )

    _check_language = field_validator("language")(_supported)


class TaskAccepted(BaseModel):
    job_id: str
    status: Status
    status_url: str


class ApprovalRequest(BaseModel):
    approved: bool
    comment: str = Field(default="", max_length=500)


class ApprovalAccepted(BaseModel):
    job_id: str
    status: Status
    approved: bool


class Health(BaseModel):
    status: str
    queue_length: int


class ReindexRequest(BaseModel):
    force: bool = Field(default=False, description="Reindexar aunque el contenido no haya cambiado")
    language: str = Field(default=DEFAULT_LANGUAGE, description="Idioma de los textos del job")

    _check_language = field_validator("language")(_supported)
