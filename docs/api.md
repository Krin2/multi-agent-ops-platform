# API, cola y worker

La API **no ejecuta agentes**: valida la solicitud, crea el job en Redis y lo encola. Un proceso
aparte (`python -m ops_platform.worker`) toma los jobs y ejecuta el grafo. Así el event loop de la
API nunca espera al LLM y se puede escalar el worker por separado.

```text
cliente ─POST /tasks─► API ──LPUSH──► queue:tasks ──BRPOP──► worker ─► grafo (LLM, RAG)
   ▲                    │                                        │
   └── GET /tasks/{id} ─┴──────────── job:{id} (hash en Redis) ◄──┘
```

## Endpoints

| Método | Ruta | Descripción |
|---|---|---|
| `POST` | `/tasks` | Encola una solicitud (`{"query": "..."}`, 3–2000 caracteres). Responde `202` con `job_id`. |
| `GET` | `/tasks/{id}` | Estado, resultado o error del job. |
| `POST` | `/tasks/{id}/approve` | Decisión humana para un job en `WAITING_APPROVAL`. `409` si no lo está. |
| `GET` | `/tasks` | Lista tus tareas (admin: todas). |
| `GET` | `/kb/status` | **Admin.** Versión, fragmentos y estado de cada almacén vectorial. |
| `POST` | `/kb/reindex` | **Admin.** Encola un reindexado (`{"force": false}`); se sigue como un job más. |
| `POST` | `/auth/login` | Devuelve el token JWT (ver [auth.md](auth.md)). |
| `GET` | `/health` | Comprueba Redis y devuelve la longitud de la cola. |
| `GET` | `/docs` | Documentación interactiva (OpenAPI). |

Entradas y salidas son modelos Pydantic (`api/schemas.py`, `infra/models.py`). Si Redis no responde,
la API devuelve `503`.

## Estados de un job

`PENDING → RUNNING → DONE | FAILED | REJECTED`, y `RUNNING → WAITING_APPROVAL → PENDING → RUNNING`
cuando el grafo se pausa esperando a una persona.

- **Timeout**: `JOB_TIMEOUT_SECONDS`; al vencer el job queda `FAILED`.
- **Errores**: cualquier excepción deja `FAILED` con el mensaje; nunca queda en `RUNNING`.
- **Latido (lease)**: el worker renueva `job:{id}:lease`. Si el worker muere, la siguiente consulta
  marca el job `FAILED` en lugar de dejarlo colgado.
- **Transiciones atómicas** (`WATCH`): dos aprobaciones simultáneas no reanudan el job dos veces.
- **Concurrencia**: `WORKER_CONCURRENCY` jobs a la vez por worker.
- **TTL**: los jobs vencen a las `JOB_TTL_SECONDS`.
## Persistencia del grafo (checkpointer)

El worker compila el grafo con `AsyncRedisSaver` (`worker/checkpointing.py`), que requiere **Redis
Stack** (RediSearch + RedisJSON). Cada job usa su `job_id` como `thread_id`, de modo que:

- el estado se guarda tras cada nodo y un worker reiniciado puede retomar el job;
- un grafo pausado por una aprobación humana conserva su estado hasta que llega la decisión;
- los checkpoints vencen a los `CHECKPOINT_TTL_MINUTES` (el TTL se renueva al leer).

`tests/test_integration_redis.py` (marcada `integration`) comprueba que otra conexión recupera el
estado y que los hilos están aislados. Se ejecuta con un Redis Stack accesible en `REDIS_TEST_URL`
(por defecto `redis://localhost:16379/0`) y se omite si no lo hay.
