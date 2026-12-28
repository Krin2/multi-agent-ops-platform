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
| `POST` | `/tasks` | Encola una solicitud (`{"query": "...", "language": "es"}`; `query` de 3 a 2000 caracteres; `language` es `es` o `en`, por defecto `es`). La respuesta y los textos del sistema salen en ese idioma. Responde `202` con `job_id`. |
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

## Todo es asíncrono

El requisito es que nada bloquee el event loop. Se comprueba en tres niveles:

- **Reglas de `ruff`** (`ASYNC`): detectan `requests`, `time.sleep` y E/S de archivos dentro de `async def`.
- **Auditoría estática** (`tests/test_async_audit.py`): ningún módulo importa `requests`, `sqlite3`
  ni el cliente de Redis síncrono; ninguna función `async` llama a `open`, `read_text`,
  `time.sleep` ni a `.invoke()`/`.batch()` de LangChain (se usa `ainvoke`).
- **Medición**: un temporizador de 10 ms corre mientras la API atiende 8 logins simultáneos y 200
  tareas concurrentes; el retraso máximo del loop debe ser menor que 150 ms (logins) y 1,5 s (ráfaga de 200 tareas). Con el hash
  Argon2 ejecutado dentro del loop el retraso medido es de ~800 ms, así que la prueba lo detecta.

Los trabajos de CPU o de E/S de archivos (hash de contraseñas, lectura del índice local, BM25,
carga de documentos) se ejecutan con `asyncio.to_thread`.
