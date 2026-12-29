"""Modelos de los límites de infraestructura: el estado de un job y los mensajes de la cola."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class Status(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    DONE = "DONE"
    FAILED = "FAILED"
    REJECTED = "REJECTED"


TERMINAL = frozenset({Status.DONE, Status.FAILED, Status.REJECTED})


class Job(BaseModel):
    """Estado de un job tal como lo ve quien lo consulta."""

    job_id: str
    status: Status
    query: str
    owner_id: str | None = None
    owner_role: str | None = None
    language: str = "es"  # idioma en el que se redacta lo que lee el usuario
    conversation_id: str | None = None  # hilo del checkpointer: varias consultas comparten contexto
    created_at: str
    updated_at: str
    result: str | None = None
    error: str | None = None
    pending_approval: dict | None = None
    approval: dict | None = None
    order: dict | None = None
    usage: dict | None = None  # tokens y costo en USD de la ejecución (ver `worker.usage`)
    trace_id: str | None = None
    vector_backend: str | None = None
    degraded: bool = False


class QueueMessage(BaseModel):
    """Trabajo pendiente: ejecutar un job nuevo o reanudar uno pausado con la decisión humana."""

    job_id: str
    kind: Literal["run", "resume", "reindex"] = "run"
    decision: dict | None = Field(default=None)  # resume: decisión; reindex: {"force": bool}


class KnowledgeStatus(BaseModel):
    """Estado de la base de conocimiento, tal como lo dejó la última ingesta."""

    version: str | None = None
    documents: int = 0
    chunks: int = 0
    embedding_model: str | None = None
    stores: dict[str, dict] = Field(default_factory=dict)  # nombre -> {ok, count, error}
    updated_at: str | None = None
    last_job_id: str | None = None
