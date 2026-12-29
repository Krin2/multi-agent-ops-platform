# Multi-Agent Ops Platform

Plataforma multi-agente asíncrona para analizar y operar una tienda: un **supervisor** coordina a un
investigador, un analista y un sintetizador; el investigador consulta una base de conocimiento con
**RAG híbrido**; las acciones con costo exigen **aprobación humana**; el estado se **persiste** y cada
ejecución deja una **traza** completa.

![Interfaz](docs/screenshots/05-usuario-en-oscuro.png)

## Inicio rápido

Requisitos: Docker con Compose v2 y claves de OpenAI y Pinecone.

```bash
git clone git@github.com:Krin2/multi-agent-ops-platform.git && cd multi-agent-ops-platform
./run.sh          # Windows: .\run.ps1
```

El script crea el `.env` desde [.env.example](.env.example), genera un `JWT_SECRET` aleatorio y pide las
claves que falten (`OPENAI_API_KEY`, `PINECONE_API_KEY`). Luego levanta Redis Stack, Chroma, Phoenix,
la ingesta, la API y el worker. En una máquina limpia queda lista en menos de un minuto.

| Qué | Dónde |
|---|---|
| Interfaz web | <http://localhost:8000/> |
| Documentación de la API (OpenAPI) | <http://localhost:8000/docs> |
| Trazas (Arize Phoenix) | <http://localhost:6006> |

### Cuentas de demostración

La pantalla de acceso tiene botones de acceso rápido para ambas cuentas.

| Rol | Correo | Contraseña | Puede |
|---|---|---|---|
| Administrador | `admin@demo.local` | `demo-admin-2026` | Todo lo del usuario, ver todas las tareas, aprobar o rechazar órdenes, reindexar la base de conocimiento |
| Usuario | `user@demo.local` | `demo-user-2026` | Enviar consultas, solicitar órdenes y ver sus propias tareas |

Son credenciales **solo de demostración**: se definen en `.env.example`, se crean al arrancar y no dan
acceso a nada fuera del proyecto. Con las variables `DEMO_*` vacías no se crea ninguna cuenta.

### Probar una aprobación (paso a paso)

Una orden de reposición es una acción crítica: el grafo se pausa y espera a un administrador.

1. Entra como **Usuario** (botón de acceso rápido) y, en *Ejemplos*, elige el que lleva la etiqueta
   **Requiere aprobación**: «Analiza las ventas de la Aroma X y genera una orden de reposición de
   100 unidades». Envíalo. La tarea pasa a **Esperando aprobación**.
2. Cierra sesión y entra como **Administrador**. En **Aprobaciones** aparece el ticket con el
   producto, la cantidad, el costo y el plazo del proveedor.
3. Pulsa **Aprobar** (o **Rechazar**, con un comentario opcional). El worker reanuda el grafo desde el
   punto guardado en Redis y la tarea queda **Completada** con la orden emitida (o **Rechazada**).

Cada tarea completada admite **Repreguntar sobre esto** (`conversation_id` en la API): la nueva
consulta comparte el hilo del checkpointer y ve el contexto anterior. La tarjeta de cada tarea
muestra sus tokens y, con `LLM_PRICES` definido en `.env`, su costo en dólares.

El usuario no puede aprobar su propia solicitud: el endpoint `POST /tasks/{id}/approve` exige el
rol de administrador. El texto de la respuesta sale en el idioma elegido al enviar la consulta
(`language` en `POST /tasks`: `es` o `en`).

### Probar la API

```bash
TOKEN=$(curl -s localhost:8000/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"user@demo.local","password":"demo-user-2026"}' | jq -r .access_token)

curl -s localhost:8000/tasks -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"query":"¿Cuánto crecieron las ventas de la cafetera Aroma X y conviene ampliar el stock?"}'
# → {"job_id":"…","status":"PENDING","status_url":"/tasks/…"}   y luego GET /tasks/{job_id}
```

## Cómo funciona

### Grafo de agentes

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	supervisor(supervisor)
	research(research)
	analyst(analyst)
	synthesizer(synthesizer)
	validator(validator)
	propose_action(propose_action)
	approval(approval)
	execute_action(execute_action)
	__end__([<p>__end__</p>]):::last
	__start__ --> supervisor;
	analyst --> supervisor;
	approval --> execute_action;
	propose_action -.-> __end__;
	propose_action -.-> approval;
	research --> supervisor;
	supervisor -.-> analyst;
	supervisor -.-> research;
	supervisor -. &nbsp;synthesize&nbsp; .-> synthesizer;
	synthesizer --> validator;
	validator -.-> __end__;
	validator -.-> propose_action;
	validator -.-> supervisor;
	execute_action --> __end__;
	subgraph legend[Leyenda]
		direction TB
		key_orchestrator("Orquestador"):::orchestrator
		key_specialist("Especialista (usa herramientas)"):::specialist
		key_output("Respuesta y validación"):::output
		key_hitl("Humano en el bucle"):::hitl
		f1[ ] -->|transición fija| f2[ ]
		c1[ ] -.->|transición condicional| c2[ ]
	end
	linkStyle 0 stroke:#6b7280,stroke-width:2px
	linkStyle 1 stroke:#6b7280,stroke-width:2px
	linkStyle 2 stroke:#d9820b,stroke-width:2px
	linkStyle 3 stroke:#d9820b,stroke-width:2px
	linkStyle 4 stroke:#d9820b,stroke-width:2px
	linkStyle 5 stroke:#6b7280,stroke-width:2px
	linkStyle 6 stroke:#4f46e5,stroke-width:2px
	linkStyle 7 stroke:#4f46e5,stroke-width:2px
	linkStyle 8 stroke:#4f46e5,stroke-width:2px
	linkStyle 9 stroke:#6b7280,stroke-width:2px
	linkStyle 10 stroke:#4f46e5,stroke-width:2px
	linkStyle 11 stroke:#d9820b,stroke-width:2px
	linkStyle 12 stroke:#4f46e5,stroke-width:2px
	linkStyle 13 stroke:#d9820b,stroke-width:2px
	linkStyle 14 stroke:#6b7280,stroke-width:2px
	linkStyle 15 stroke:#4f46e5,stroke-width:2px
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
	classDef orchestrator fill:#e0dcff,stroke:#4f46e5,stroke-width:2px,color:#171a2b
	classDef specialist fill:#d6ecff,stroke:#2b7bd6,color:#171a2b
	classDef output fill:#d9f3e6,stroke:#0f8a5f,color:#171a2b
	classDef hitl fill:#ffe9c2,stroke:#d9820b,stroke-width:2px,color:#171a2b
	class supervisor orchestrator;
	class research specialist;
	class analyst specialist;
	class synthesizer output;
	class validator output;
	class propose_action hitl;
	class approval hitl;
	class execute_action hitl;
	style legend fill:transparent,stroke:#9aa1c4,stroke-dasharray: 4 4
	style f1 fill:transparent,stroke:transparent
	style f2 fill:transparent,stroke:transparent
	style c1 fill:transparent,stroke:transparent
	style c2 fill:transparent,stroke:transparent
```

**Cómo leer el diagrama**

| Elemento | Significado |
|---|---|
| Línea continua gris | Transición fija: siempre ocurre (por ejemplo, `research` vuelve al `supervisor`). |
| Línea punteada violeta | Transición condicional: una función decide el destino al ejecutar (por ejemplo, a quién delega el `supervisor`). |
| Línea punteada naranja | Transición condicional dentro del camino de la acción crítica, que termina en la aprobación humana. |
| Nodo violeta | Orquestador (`supervisor`). |
| Nodo azul | Especialistas que usan herramientas (`research`, `analyst`). |
| Nodo verde | Redacción y validación de la respuesta (`synthesizer`, `validator`). |
| Nodo naranja | Humano en el bucle: propuesta, aprobación y ejecución de la orden. |

- **supervisor** revisa cada aporte con una rúbrica y decide quién sigue; el **código** tiene la última
  palabra (guardas, límite de pasos y de revisiones).
- **research** usa la herramienta `search_knowledge` (RAG híbrido) y cita sus fuentes.
- **analyst** calcula y clasifica sentimiento con herramientas deterministas; nunca "de cabeza".
- **synthesizer** redacta con citas y **validator** comprueba en código que las fuentes existan y que
  cada cifra tenga respaldo.
- **propose_action → approval → execute_action**: si se pide ejecutar una orden, el grafo se
  *interrumpe*, queda en Redis y espera a un administrador. Solo un `true` explícito la emite.

Más detalle en [docs/agents.md](docs/agents.md).

### Diagramas

| Diagrama | Qué muestra | Dónde |
|---|---|---|
| Grafo de agentes | Supervisor, agentes, guardas y aprobación humana | [Grafo de agentes](#grafo-de-agentes) arriba y [agents.md](docs/agents.md) |
| Dependencias entre capas | Qué capa puede importar a cuál (verificado por prueba) | [architecture.md](docs/architecture.md#dependencias-permitidas) |
| Flujo de ingesta | Carga, fragmentación, embeddings e indexado en Pinecone y Chroma | [rag.md](docs/rag.md#flujo-de-ingesta) |
| Recuperación híbrida | Ramas vectorial y BM25, fusión RRF y rerank | [rag.md](docs/rag.md#recuperación) |
| Trazas de los 5 recorridos | Capturas de Phoenix | [evidence/e2e.md](docs/evidence/e2e.md) |
| Interfaz | Capturas de la interfaz en ambos temas e idiomas | [ui.md](docs/ui.md) |

### Piezas

| Pieza | Qué hace | Documento |
|---|---|---|
| **LLM** | OpenAI con 3 intentos; si no responde, Anthropic con otros 3. Salida validada con Pydantic | [llm-layer](docs/llm-layer.md) |
| **RAG** | Pinecone (principal) y Chroma (respaldo) con los mismos datos; BM25 + vectores + fusión RRF; rerank opcional; si fallan los embeddings, solo BM25 | [rag](docs/rag.md) |
| **API y worker** | FastAPI encola y consulta; un worker aparte ejecuta el grafo. Estados, timeout, latido y transiciones atómicas | [api](docs/api.md) |
| **Persistencia** | Redis Stack: jobs, cola, usuarios y checkpoints de LangGraph por conversación (`thread_id`), con AOF y versiones de imagen fijas | [api](docs/api.md) |
| **Auth** | JWT + Argon2, roles admin/user, tareas aisladas por dueño | [auth](docs/auth.md) |
| **Observabilidad** | Phoenix con OpenInference: un span raíz por job y todo el grafo debajo | [observability](docs/observability.md) |
| **Interfaz** | HTML/CSS/JS sin build; tema claro/oscuro; español e inglés extensible | [ui](docs/ui.md) |
| **Operación** | Compose, scripts, ejecución sin Docker, problemas frecuentes | [operations](docs/operations.md) |

La organización por capas y sus reglas de dependencia (verificadas por una prueba) están en
[docs/architecture.md](docs/architecture.md). Las decisiones y sus motivos, en
[docs/adr](docs/adr/README.md).

## Evidencia

- **Cinco recorridos reales** de punta a punta (ventas con recomendación, política, orden aprobada,
  orden rechazada, análisis de sentimiento), con la traza de cada uno en Phoenix y su duración,
  tokens y costo en dólares (los cinco suman unos 0,04 USD con los precios configurados):
  [docs/evidence/e2e.md](docs/evidence/e2e.md). Se repiten con `pytest -m e2e tests/e2e`.
- **Calidad de la recuperación** sobre 25 preguntas con respuesta conocida (`rag evaluate`), con la
  limitación de que el corpus es pequeño:

| Configuración | Hit@4 | MRR | nDCG |
|---|---:|---:|---:|
| BM25 | 0,92 | 0,86 | 0,88 |
| Vectorial | 0,96 | 0,89 | 0,89 |
| Híbrido (RRF) | 0,92 | 0,88 | 0,89 |
| Híbrido + rerank | 0,92 | 0,92 | 0,92 |

  El híbrido no supera al vectorial en este corpus; la discusión honesta está en [docs/rag.md](docs/rag.md).

## Calidad y seguridad

- Más de 460 pruebas, con modelos y servicios simulados; las de integración y e2e usan servicios reales.
- `ruff` (incluidas las reglas `ASYNC` y `S`), dependencias fijadas, Python 3.12+.
- **Todo asíncrono**: una auditoría automática prohíbe `requests`, `time.sleep`, Redis síncrono y
  `.invoke()` en el código, y mide que el event loop no se bloquee bajo carga.
- **Pydantic en cada frontera**: configuración, API, mensajes de cola, herramientas y salidas del LLM.
- **Sin secretos en el código ni en el historial**: `.env` no se versiona y `scripts/check_secrets.py`
  corre en cada commit (`--history` revisa todo el historial). Ningún nombre de modelo o índice está
  escrito en el código (una prueba lo exige).

## Desarrollo

```bash
python -m venv .venv && . .venv/bin/activate     # .venv\Scripts\Activate.ps1 en Windows
pip install -e ".[dev]"
cp .env.example .env                              # completar las claves; .env no se versiona
pytest && ruff check .
```

Estructura: `src/ops_platform/{llm,rag,tools,agents,graph,auth,infra,observability,worker,api}`,
`data/knowledge` (corpus de la tienda ficticia), `data/eval` (preguntas de evaluación),
`tests/`, `docs/` y `scripts/`.