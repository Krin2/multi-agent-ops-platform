"""Contratos de la API: todo lo que entra y sale pasa por estos modelos."""

from pydantic import BaseModel, Field

from ops_platform.infra import Status


class TaskRequest(BaseModel):
    query: str = Field(
        min_length=3, max_length=2000, description="Solicitud para el sistema multi-agente"
    )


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
