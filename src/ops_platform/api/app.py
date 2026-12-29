"""API REST: encola tareas del sistema multi-agente y expone su estado.

Ningún endpoint ejecuta el grafo ni llama al LLM: solo hablan con Redis (cliente asíncrono), así
que el event loop nunca se bloquea. El trabajo lo hace `ops_platform.worker` en otro proceso.

Roles: `user` envía y ve sus tareas; `admin` ve todas y aprueba acciones críticas.
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.security import OAuth2PasswordRequestForm
from fastapi.staticfiles import StaticFiles
from redis.exceptions import RedisError

from ops_platform.api.deps import AdminOnly, CurrentUser, get_store, get_users
from ops_platform.api.schemas import (
    ApprovalAccepted,
    ApprovalRequest,
    Health,
    ReindexRequest,
    TaskAccepted,
    TaskRequest,
)
from ops_platform.auth import UserStore, create_token, demo_accounts, seed_demo_users
from ops_platform.auth.models import DemoAccount, LoginRequest, TokenResponse
from ops_platform.errors import AuthenticationError, ConfigurationError
from ops_platform.infra import Job, JobStore, KnowledgeStatus, QueueMessage, Status, create_redis
from ops_platform.languages import msg
from ops_platform.settings import Settings, get_settings

STATIC_DIR = Path(__file__).parent / "static"
UI_CSP = "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'"


def create_app(
    store: JobStore | None = None,
    settings: Settings | None = None,
    users: UserStore | None = None,
) -> FastAPI:
    """En las pruebas se inyectan `store` y `users` sobre fakeredis."""
    cfg = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        redis = None
        if store is None:
            redis = create_redis(cfg)
            app.state.store = JobStore(redis, cfg.job_ttl_seconds, cfg.lease_seconds)
            app.state.users = UserStore(redis)
        await seed_demo_users(app.state.users, cfg)
        yield
        if redis is not None:
            await redis.aclose()

    app = FastAPI(
        title="Multi-Agent Ops Platform",
        version="1.0.0",
        description="Encola tareas para un equipo de agentes y consulta su estado.",
        lifespan=lifespan,
    )
    app.state.settings = cfg
    if store is not None:  # disponible aunque el cliente de prueba no ejecute el lifespan
        app.state.store = store
        app.state.users = users or UserStore(store.redis)

    @app.exception_handler(RedisError)
    async def redis_unavailable(request: Request, error: RedisError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": "Redis no disponible."})

    @app.exception_handler(ConfigurationError)
    async def misconfigured(request: Request, error: ConfigurationError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": "Servicio mal configurado."})

    # --- Autenticación ---

    async def login(users_: UserStore, email: str, password: str) -> TokenResponse:
        try:
            user = await users_.authenticate(email, password)
        except AuthenticationError as error:
            raise HTTPException(401, str(error), headers={"WWW-Authenticate": "Bearer"}) from error
        token, expires_in = create_token(user, cfg)
        return TokenResponse(access_token=token, role=user.role, expires_in=expires_in)

    @app.post("/auth/login", response_model=TokenResponse, tags=["auth"])
    async def auth_login(
        body: LoginRequest, users_: Annotated[UserStore, Depends(get_users)]
    ) -> TokenResponse:
        return await login(users_, body.email, body.password)

    @app.post("/auth/token", response_model=TokenResponse, tags=["auth"], include_in_schema=False)
    async def auth_token(
        form: Annotated[OAuth2PasswordRequestForm, Depends()],
        users_: Annotated[UserStore, Depends(get_users)],
    ) -> TokenResponse:
        """Flujo OAuth2 de contraseña, para el botón Authorize de /docs."""
        return await login(users_, form.username, form.password)

    @app.get("/auth/demo-accounts", response_model=list[DemoAccount], tags=["auth"])
    async def auth_demo_accounts() -> list[DemoAccount]:
        """Cuentas de demostración para los botones de acceso rápido. Vacío si no hay."""
        return demo_accounts(cfg)

    @app.get("/auth/me", tags=["auth"])
    async def me(principal: CurrentUser) -> dict:
        return {"id": principal.id, "role": principal.role}

    # --- Tareas ---

    @app.post("/tasks", status_code=202, response_model=TaskAccepted, tags=["tasks"])
    async def create_task(
        body: TaskRequest,
        principal: CurrentUser,
        jobs: Annotated[JobStore, Depends(get_store)],
    ) -> TaskAccepted:
        job_id = uuid.uuid4().hex
        conversation_id = body.conversation_id or job_id  # sin id previo, se abre una conversación
        if body.conversation_id:
            # 404 (y no 403) para no revelar que la conversación existe a quien no es su dueño.
            if await jobs.conversation_owner(conversation_id) != principal.id:
                raise HTTPException(404, "Conversación no encontrada.")
            if await jobs.conversation_busy(conversation_id):
                raise HTTPException(
                    409, "La conversación tiene una consulta en curso o pendiente de aprobación."
                )
        await jobs.create(
            job_id,
            body.query,
            owner_id=principal.id,
            owner_role=principal.role.value,
            language=body.language,
            conversation_id=conversation_id,
        )
        await jobs.enqueue(QueueMessage(job_id=job_id))
        return TaskAccepted(
            job_id=job_id,
            status=Status.PENDING,
            status_url=f"/tasks/{job_id}",
            conversation_id=conversation_id,
        )

    @app.get("/tasks", response_model=list[Job], tags=["tasks"])
    async def list_tasks(
        principal: CurrentUser, jobs: Annotated[JobStore, Depends(get_store)], limit: int = 50
    ) -> list[Job]:
        """Un usuario ve solo sus tareas; el administrador, todas."""
        owner = None if principal.is_admin else principal.id
        return await jobs.list_jobs(owner, limit=min(max(limit, 1), 200))

    async def visible_job(job_id: str, principal: CurrentUser, jobs: JobStore) -> Job:
        job = await jobs.get(job_id)
        # 404 (y no 403) para no revelar que el job existe a quien no es su dueño.
        if job is None or not (principal.is_admin or job.owner_id == principal.id):
            raise HTTPException(404, "Job no encontrado.")
        return job

    @app.get("/tasks/{job_id}", response_model=Job, tags=["tasks"])
    async def get_task(
        job_id: str, principal: CurrentUser, jobs: Annotated[JobStore, Depends(get_store)]
    ) -> Job:
        return await visible_job(job_id, principal, jobs)

    @app.post(
        "/tasks/{job_id}/approve", status_code=202, response_model=ApprovalAccepted, tags=["tasks"]
    )
    async def approve_task(
        job_id: str,
        body: ApprovalRequest,
        principal: AdminOnly,
        jobs: Annotated[JobStore, Depends(get_store)],
    ) -> ApprovalAccepted:
        decision = {"approved": body.approved, "comment": body.comment}
        if await jobs.get(job_id) is None:
            raise HTTPException(404, "Job no encontrado.")
        moved = await jobs.transition(
            job_id, {Status.WAITING_APPROVAL}, Status.PENDING, approval=decision
        )
        if not moved:
            current = (await jobs.get(job_id)).status
            raise HTTPException(
                409, f"El job está en {current}; solo se aprueba en WAITING_APPROVAL."
            )
        await jobs.enqueue(QueueMessage(job_id=job_id, kind="resume", decision=decision))
        return ApprovalAccepted(job_id=job_id, status=Status.PENDING, approved=body.approved)

    # --- Base de conocimiento (solo administradores) ---

    @app.get("/kb/status", response_model=KnowledgeStatus, tags=["knowledge"])
    async def kb_status(
        principal: AdminOnly, jobs: Annotated[JobStore, Depends(get_store)]
    ) -> KnowledgeStatus:
        """Versión, fragmentos y estado de cada almacén vectorial tras la última ingesta."""
        return await jobs.get_kb_status()

    @app.post("/kb/reindex", status_code=202, response_model=TaskAccepted, tags=["knowledge"])
    async def kb_reindex(
        body: ReindexRequest,
        principal: AdminOnly,
        jobs: Annotated[JobStore, Depends(get_store)],
    ) -> TaskAccepted:
        """Encola un reindexado. Es un job más: se sigue en `GET /tasks/{id}`."""
        job_id = uuid.uuid4().hex
        await jobs.create(
            job_id,
            msg("reindex_query", body.language),
            principal.id,
            principal.role.value,
            language=body.language,
        )
        await jobs.enqueue(
            QueueMessage(job_id=job_id, kind="reindex", decision={"force": body.force})
        )
        return TaskAccepted(job_id=job_id, status=Status.PENDING, status_url=f"/tasks/{job_id}")

    @app.get("/health", response_model=Health, tags=["ops"])
    async def health(jobs: Annotated[JobStore, Depends(get_store)]) -> Health:
        await jobs.ping()
        return Health(status="ok", queue_length=await jobs.queue_length())

    # --- Interfaz web: archivos estáticos, sin paso de build ---

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/ui"):
            response.headers.setdefault("Content-Security-Policy", UI_CSP)
        return response

    @app.get("/", include_in_schema=False)
    async def root() -> RedirectResponse:
        return RedirectResponse("/ui/")

    app.mount("/ui", StaticFiles(directory=STATIC_DIR, html=True), name="ui")
    return app
