"""API REST: encola tareas del sistema multi-agente y expone su estado.

Ningún endpoint ejecuta el grafo ni llama al LLM: solo hablan con Redis (cliente asíncrono), así
que el event loop nunca se bloquea. El trabajo lo hace `ops_platform.worker` en otro proceso.
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError

from ops_platform.api.schemas import (
    ApprovalAccepted,
    ApprovalRequest,
    Health,
    TaskAccepted,
    TaskRequest,
)
from ops_platform.infra import Job, JobStore, QueueMessage, Status, create_redis
from ops_platform.settings import Settings, get_settings


def create_app(store: JobStore | None = None, settings: Settings | None = None) -> FastAPI:
    """En las pruebas se inyecta un `JobStore` sobre fakeredis."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        redis = None
        if store is None:
            cfg = settings or get_settings()
            redis = create_redis(cfg)
            app.state.store = JobStore(redis, cfg.job_ttl_seconds, cfg.lease_seconds)
        else:
            app.state.store = store
        yield
        if redis is not None:
            await redis.aclose()

    app = FastAPI(
        title="Multi-Agent Ops Platform",
        version="1.0.0",
        description="Encola tareas para un equipo de agentes y consulta su estado.",
        lifespan=lifespan,
    )

    if store is not None:  # disponible aunque el cliente de prueba no ejecute el lifespan
        app.state.store = store

    @app.exception_handler(RedisError)
    async def redis_unavailable(request: Request, error: RedisError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": "Redis no disponible."})

    def jobs(request: Request) -> JobStore:
        return request.app.state.store

    @app.post("/tasks", status_code=202, response_model=TaskAccepted)
    async def create_task(body: TaskRequest, request: Request) -> TaskAccepted:
        job_id = uuid.uuid4().hex
        await jobs(request).create(job_id, body.query)
        await jobs(request).enqueue(QueueMessage(job_id=job_id))
        return TaskAccepted(job_id=job_id, status=Status.PENDING, status_url=f"/tasks/{job_id}")

    @app.get("/tasks/{job_id}", response_model=Job)
    async def get_task(job_id: str, request: Request) -> Job:
        job = await jobs(request).get(job_id)
        if job is None:
            raise HTTPException(404, "Job no encontrado.")
        return job

    @app.post("/tasks/{job_id}/approve", status_code=202, response_model=ApprovalAccepted)
    async def approve_task(
        job_id: str, body: ApprovalRequest, request: Request
    ) -> ApprovalAccepted:
        store_ = jobs(request)
        decision = {"approved": body.approved, "comment": body.comment}
        if await store_.get(job_id) is None:
            raise HTTPException(404, "Job no encontrado.")
        moved = await store_.transition(
            job_id, {Status.WAITING_APPROVAL}, Status.PENDING, approval=decision
        )
        if not moved:
            current = (await store_.get(job_id)).status
            raise HTTPException(
                409, f"El job está en {current}; solo se aprueba en WAITING_APPROVAL."
            )
        await store_.enqueue(QueueMessage(job_id=job_id, kind="resume", decision=decision))
        return ApprovalAccepted(job_id=job_id, status=Status.PENDING, approved=body.approved)

    @app.get("/health", response_model=Health)
    async def health(request: Request) -> Health:
        await jobs(request).ping()
        return Health(status="ok", queue_length=await jobs(request).queue_length())

    return app
