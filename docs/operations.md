# Puesta en marcha y operación

## Un comando

Requisitos: Docker (con Compose v2) y claves de OpenAI y Pinecone.

```bash
./run.sh        # Linux / macOS
.\run.ps1       # Windows (PowerShell)
```

El script:

1. crea `.env` desde `.env.example` si no existe;
2. genera un `JWT_SECRET` aleatorio si está vacío;
3. exige `OPENAI_API_KEY` y `PINECONE_API_KEY` (si faltan, lo dice y se detiene);
4. ejecuta `docker compose up --build -d` y espera a que la API responda.

Después: interfaz en <http://localhost:8000/>, documentación de la API en
<http://localhost:8000/docs> y trazas en <http://localhost:6006>. Para detener todo:
`docker compose down` (con `-v` se borran también los datos).

## Servicios

| Servicio | Imagen | Función |
|---|---|---|
| `redis` | `redis/redis-stack-server:7.4.0-v8` | Estado de jobs, cola, usuarios y checkpoints del grafo (exige RediSearch + RedisJSON). Con AOF activado. |
| `chroma` | `chromadb/chroma:1.5.9` | Base vectorial de respaldo (mismos datos que Pinecone). |
| `phoenix` | `arizephoenix/phoenix:version-23.0.0` | Trazas y su interfaz. |

Las imágenes llevan versión fija para que el despliegue sea reproducible (una prueba rechaza
`latest`); la de Chroma coincide con el cliente fijado en `pyproject.toml`. Para actualizarlas,
cambia la etiqueta en `docker-compose.yml` y vuelve a ejecutar las pruebas de integración.

### Persistencia de Redis

Un volumen por sí solo no basta: sin AOF, Redis guarda snapshots ocasionales y un reinicio pierde lo
escrito desde el último. El servicio arranca con `REDIS_ARGS="--appendonly yes --appendfsync
everysec"`, que registra cada escritura (fsync por segundo): tareas, usuarios y checkpoints
sobreviven a `docker compose restart` y a `down` + `up` (sin `-v`). En el peor caso se pierde el
último segundo.
| `ingest` | esta imagen | Indexa `data/knowledge` en Pinecone y Chroma y termina; el worker espera a que acabe. |
| `api` | esta imagen | FastAPI: interfaz, endpoints, autenticación. |
| `worker` | esta imagen | Ejecuta el grafo de agentes. Escalable: `docker compose up -d --scale worker=3`. |

Las direcciones entre servicios (`REDIS_URL`, `CHROMA_HOST`, `PHOENIX_COLLECTOR_ENDPOINT`) las fija
`docker-compose.yml`; el resto de la configuración sale de `.env`. La imagen no contiene `.env`
(ver `.dockerignore`) y corre como usuario sin privilegios.

## Sin Docker

```bash
python -m venv .venv && . .venv/bin/activate     # .venv\Scripts\Activate.ps1 en Windows
pip install -e ".[dev]"
cp .env.example .env                              # y completar las claves
docker run -d -p 6379:6379 redis/redis-stack-server   # Redis Stack es obligatorio
python -m ops_platform.rag.cli ingest             # una vez
python -m ops_platform.worker &                   # el proceso que ejecuta los agentes
python -m ops_platform.api                        # API e interfaz en :8000
```

Consulta desde la terminal, sin API: `python -m ops_platform.ask "¿Cuánto crecieron las ventas?"`.

## Calidad del código

```bash
ruff check . && ruff format --check .
pytest                      # unitarias; las de integración se omiten si no hay servicios
pytest -m integration       # con Redis Stack (REDIS_TEST_URL) y Chroma (CHROMA_TEST_PORT)
python scripts/check_secrets.py --history   # busca credenciales en todo el historial de git
```

El hook `pre-commit` (`scripts/setup-hooks.ps1`) ejecuta el escáner de secretos sobre lo que se
va a confirmar.

## Regenerar la evidencia

Con el stack levantado (`.\run.ps1`) y `LLM_PRICES` definido en `.env` (para que el costo salga en
la tabla):

```powershell
$env:E2E_BASE_URL = "http://localhost:8000"; $env:E2E_REPORT = "reporte.json"
pytest -m e2e tests/e2e                         # 5 recorridos reales (~4 min, unos centavos)
node scripts/phoenix_evidence.mjs reporte.json  # capturas de Phoenix y docs/evidence/e2e.md
```

Si `LLM_PRICES` no está definido, la columna de costo dice «n/d»: el costo nunca se estima.

## Problemas frecuentes

| Síntoma | Causa y solución |
|---|---|
| `run.sh` pide completar claves | `OPENAI_API_KEY` o `PINECONE_API_KEY` vacías en `.env`. |
| El worker no arranca | La ingesta falló (clave de Pinecone/OpenAI inválida): `docker compose logs ingest`. |
| Un job queda `FAILED` con "Tiempo excedido" | Sube `JOB_TIMEOUT_SECONDS`. |
| Respuestas marcadas como degradadas | Pinecone o los embeddings no respondieron; ver [rag.md](rag.md). |
| Phoenix responde 401 a las trazas | La imagen de Phoenix activa la autenticación por defecto; el compose la desactiva (`PHOENIX_ENABLE_AUTH=false`, solo para uso local). En un entorno real, configura auth y la clave de la API de Phoenix. |
| Sin trazas en Phoenix | Revisa `PHOENIX_COLLECTOR_ENDPOINT`; vacío las desactiva. |