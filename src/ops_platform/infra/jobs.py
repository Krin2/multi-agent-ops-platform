"""Estado de los jobs y cola de trabajo en Redis (cliente asíncrono).

- `job:{id}`            hash con el estado del job (lo que lee `GET /tasks/{id}`).
- `job:{id}:lease`      latido del worker; si desaparece con el job en RUNNING, el worker murió.
- `queue:tasks`         lista FIFO (LPUSH + BRPOP) con los trabajos pendientes.
- `jobs:index`          conjunto ordenado por fecha con todos los jobs (vista del administrador).
- `owner:{id}:jobs`     el mismo índice, por dueño.
- `conv:{id}:owner`     dueño de una conversación; `conv:{id}:last` su última consulta.

Los checkpoints de LangGraph viven en otras claves, gestionadas por `AsyncRedisSaver`.
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime

from redis.asyncio import Redis
from redis.exceptions import WatchError

from ops_platform.infra.models import TERMINAL, Job, KnowledgeStatus, QueueMessage, Status

QUEUE_KEY = "queue:tasks"
INDEX_KEY = "jobs:index"
JSON_FIELDS = ("pending_approval", "approval", "order", "usage")
KB_KEY = "kb:status"
CONVERSATION_TTL = 7 * 86400  # una conversación se puede retomar durante una semana


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _encode(fields: dict) -> dict[str, str]:
    return {
        k: json.dumps(v, ensure_ascii=False) if k in JSON_FIELDS else str(v)
        for k, v in fields.items()
        if v is not None
    }


def _decode(raw: dict[str, str]) -> Job:
    data: dict = dict(raw)
    for name in JSON_FIELDS:
        if name in data:
            data[name] = json.loads(data[name])
    if "degraded" in data:
        data["degraded"] = data["degraded"] == "True"
    return Job.model_validate(data)


class JobStore:
    def __init__(self, redis: Redis, ttl_seconds: int = 86400, lease_seconds: int = 30):
        self.redis = redis
        self.ttl = ttl_seconds
        self.lease_seconds = lease_seconds

    @staticmethod
    def key(job_id: str) -> str:
        return f"job:{job_id}"

    @staticmethod
    def owner_key(owner_id: str) -> str:
        return f"owner:{owner_id}:jobs"

    async def create(
        self,
        job_id: str,
        query: str,
        owner_id: str | None = None,
        owner_role: str | None = None,
        language: str = "es",
        conversation_id: str | None = None,
    ) -> None:
        stamp = now()
        fields = {
            "job_id": job_id,
            "status": Status.PENDING,
            "query": query,
            "owner_id": owner_id,
            "owner_role": owner_role,
            "language": language,
            "conversation_id": conversation_id,
            "created_at": stamp,
            "updated_at": stamp,
        }
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.hset(self.key(job_id), mapping=_encode(fields))
            pipe.expire(self.key(job_id), self.ttl)
            pipe.zadd(INDEX_KEY, {job_id: time.time()})
            if owner_id:
                pipe.zadd(self.owner_key(owner_id), {job_id: time.time()})
            if conversation_id:
                pipe.set(f"conv:{conversation_id}:owner", owner_id or "", ex=CONVERSATION_TTL)
                pipe.set(f"conv:{conversation_id}:last", job_id, ex=CONVERSATION_TTL)
            await pipe.execute()

    async def conversation_owner(self, conversation_id: str) -> str | None:
        """Dueño de la conversación, o None si no existe (o venció)."""
        return await self.redis.get(f"conv:{conversation_id}:owner")

    async def conversation_busy(self, conversation_id: str) -> bool:
        """¿La última consulta sigue en curso o esperando aprobación?

        Una conversación comparte un único hilo del checkpointer: dos consultas a la vez
        mezclarían su estado, y una pausada en `interrupt()` debe resolverse primero.
        """
        last = await self.redis.get(f"conv:{conversation_id}:last")
        job = await self.get(last) if last else None
        return job is not None and job.status not in TERMINAL

    async def update(self, job_id: str, **fields) -> None:
        """Actualiza campos. `status` acepta un `Status`; un valor None se ignora."""
        fields["updated_at"] = now()
        await self.redis.hset(self.key(job_id), mapping=_encode(fields))
        if fields.get("status") in TERMINAL:
            await self.redis.expire(self.key(job_id), self.ttl)

    async def transition(self, job_id: str, expected: set[Status], new: Status, **fields) -> bool:
        """Cambia de estado solo si el actual es uno de `expected` (atómico con WATCH).

        Evita, por ejemplo, que dos aprobaciones simultáneas reanuden el mismo job dos veces.
        """
        key = self.key(job_id)
        async with self.redis.pipeline(transaction=True) as pipe:
            try:
                await pipe.watch(key)
                if await pipe.hget(key, "status") not in {s.value for s in expected}:
                    await pipe.unwatch()
                    return False
                pipe.multi()
                pipe.hset(key, mapping=_encode({**fields, "status": new, "updated_at": now()}))
                await pipe.execute()
                return True
            except WatchError:
                return False

    async def get(self, job_id: str) -> Job | None:
        raw = await self.redis.hgetall(self.key(job_id))
        if not raw:
            return None
        job = _decode(raw)
        if await self._lost(job):
            error = "El worker dejó de responder mientras ejecutaba el job."
            if await self.transition(job_id, {Status.RUNNING}, Status.FAILED, error=error):
                job.status, job.error = Status.FAILED, error
        return job

    async def list_jobs(self, owner_id: str | None = None, limit: int = 50) -> list[Job]:
        """Los más recientes primero; de un dueño, o todos si `owner_id` es None."""
        key = INDEX_KEY if owner_id is None else self.owner_key(owner_id)
        ids = await self.redis.zrevrange(key, 0, limit - 1)
        jobs = [await self.get(job_id) for job_id in ids]
        return [job for job in jobs if job is not None]  # los vencidos por TTL desaparecen

    async def _lost(self, job: Job) -> bool:
        """RUNNING sin latido del worker y pasado el período de gracia."""
        if job.status != Status.RUNNING:
            return False
        if await self.redis.exists(f"{self.key(job.job_id)}:lease"):
            return False
        age = (datetime.now(UTC) - datetime.fromisoformat(job.updated_at)).total_seconds()
        return age > self.lease_seconds

    async def beat(self, job_id: str) -> None:
        await self.redis.set(f"{self.key(job_id)}:lease", "1", ex=self.lease_seconds)

    async def release(self, job_id: str) -> None:
        await self.redis.delete(f"{self.key(job_id)}:lease")

    async def enqueue(self, message: QueueMessage) -> None:
        await self.redis.lpush(QUEUE_KEY, message.model_dump_json())

    async def dequeue(self, timeout: int = 1) -> QueueMessage | None:  # noqa: ASYNC109
        item = await self.redis.brpop([QUEUE_KEY], timeout=timeout)
        return QueueMessage.model_validate_json(item[1]) if item else None

    async def queue_length(self) -> int:
        return await self.redis.llen(QUEUE_KEY)

    async def get_kb_status(self) -> KnowledgeStatus:
        raw = await self.redis.get(KB_KEY)
        return KnowledgeStatus.model_validate_json(raw) if raw else KnowledgeStatus()

    async def set_kb_status(self, status: KnowledgeStatus) -> None:
        status.updated_at = now()
        await self.redis.set(KB_KEY, status.model_dump_json())

    async def ping(self) -> None:
        await self.redis.ping()
