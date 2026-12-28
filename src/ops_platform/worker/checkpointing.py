"""Checkpointer de LangGraph sobre Redis Stack (RediSearch + RedisJSON).

Cada job usa su id como `thread_id`: el estado del grafo se guarda tras cada nodo, así un job
interrumpido (aprobación humana) o un worker reiniciado retoma donde quedó. Los checkpoints vencen
a los `CHECKPOINT_TTL_MINUTES` y el TTL se renueva al leerlos.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.redis.aio import AsyncRedisSaver

from ops_platform.settings import Settings


@asynccontextmanager
async def open_checkpointer(settings: Settings) -> AsyncIterator[AsyncRedisSaver]:
    ttl = {"default_ttl": settings.checkpoint_ttl_minutes, "refresh_on_read": True}
    async with AsyncRedisSaver.from_conn_string(settings.redis_url, ttl=ttl) as saver:
        await saver.asetup()  # crea los índices si no existen
        yield saver
