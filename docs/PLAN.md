# Plan de trabajo

> Estado: ejecutado. Cada rama del plan se integró mediante su pull request; las decisiones y sus motivos están en [adr](adr/README.md) y la evidencia en [evidence/e2e.md](evidence/e2e.md).

Consolidación de los módulos 1 a 7 en un único repositorio. Cada tarea se resuelve en una rama propia, que sale de `main` y se integra mediante pull request con commits convencionales (`feat:`, `fix:`, `docs:`, `test:`, `chore:`).

## Requisitos de partida

| Capacidad | Exigencia |
|---|---|
| Conocimiento específico | RAG como herramienta del agente investigador |
| Razonamiento multi-paso | Grafo con supervisor, especialistas y validación |
| Interfaz profesional | API documentada y UI web |
| Trazabilidad | Árbol de spans y costo por ejecución, con evidencia de cinco corridas |
| Entorno | Python 3.12+, dependencias fijadas, variables de entorno, un solo comando de arranque |

Fuera de alcance: CI/CD y despliegue en la nube.

## Decisiones

| Tema | Decisión |
|---|---|
| Base vectorial | Pinecone principal; tras 3 intentos fallidos, Chroma. Modos: `pinecone`, `chroma`, `pinecone-only` |
| LLM | OpenAI principal; tras 3 intentos fallidos, Anthropic (opcional, por configuración) |
| Embeddings | OpenAI; si fallan, recuperación solo léxica (BM25) |
| Corpus | Tienda ficticia unificada (md, pdf y json) |
| Roles | `user`: consulta y solicita órdenes, ve sus tareas. `admin`: además aprueba órdenes, ve todas las tareas y gestiona la base de conocimiento |
| UI | HTML, CSS y JS modular sin paso de build; tema claro/oscuro; idiomas es/en con registro extensible; selector con bandera (español por defecto) |

## Seguridad

- Ninguna clave en el código ni en el historial. `.env` está excluido; solo se versiona `.env.example` sin valores reales.
- No se copian `.env`, cachés ni bases locales de las entregas anteriores.
- `scripts/check_secrets.py` se ejecuta en cada commit (hook) y sobre el historial antes de publicar.
- Nombres de índices, modelos y URLs se leen del entorno.

## Ramas

| # | Rama | Contenido |
|---|---|---|
| 0 | `chore/repo-hygiene` | `.gitignore`, `.env.example`, `pyproject.toml`, escaneo de secretos, plan |
| 1 | `feat/project-skeleton` | Capas de `src/` y configuración única |
| 2 | `feat/async-llm-layer` | Proveedores async, cadenas LCEL con Pydantic, reintentos y respaldo a Anthropic |
| 3 | `feat/rag-ingestion` | Ingesta md/pdf/json a Pinecone y Chroma; corpus unificado |
| 4 | `feat/rag-hybrid-retrieval` | BM25 + vectores + rerank; métricas |
| 4b | `feat/rag-resilience` | Pinecone → Chroma y embeddings → BM25 |
| 5 | `feat/agents-graph` | Grafo con supervisor; RAG como herramienta; herramientas validadas con Pydantic |
| 6 | `feat/api-worker` | FastAPI, cola Redis y worker |
| 6b | `feat/auth-roles` | JWT, roles, cuentas demo, propiedad de tareas |
| 7 | `feat/persistence` | Checkpointer en Redis, TTL, prueba de reinicio |
| 8 | `feat/hitl-approval` | Aprobación humana (solo administrador) |
| 9 | `feat/observability` | Phoenix y OpenInference; usuario, rol, proveedor y backend en los spans |
| 10 | `feat/ui-foundation` | Layout, login, tema claro/oscuro |
| 10b | `feat/ui-i18n` | Registro de idiomas, es/en, selector con bandera |
| 10c | `feat/ui-views` | Tareas, aprobaciones y base de conocimiento por rol |
| 11 | `test/async-audit` | Sin bloqueos en el event loop; carga |
| 12 | `feat/one-command-run` | Compose completo, `run.sh` y `run.ps1` |
| 13 | `docs/e2e-evidence` | Cinco corridas con capturas de trazas y costo |
| 14 | `docs/readme-adr` | README, documentos vinculados y ADRs |
| 15 | `chore/final-audit` | Clon en limpio, escaneo del historial, lista de verificación |

Orden: 0 → 1 → (2, 3) → 4 → 4b → 5 → 6 → 6b → 7 → 8 → 9 → 10 → 10b → 10c → 11 → 12 → 13 → 14 → 15.

## Criterios de evaluación y evidencia

| Criterio | Peso | Evidencia prevista |
|---|---|---|
| Arquitectura y coherencia | 30 % | Capas separadas; RAG dentro del flujo del agente, con prueba de integración |
| Robustez técnica | 25 % | Cero llamadas bloqueantes (regla `ASYNC` de ruff y prueba dedicada); Pydantic en API, herramientas y salidas del LLM |
| Persistencia y observabilidad | 20 % | Checkpoints en Redis con prueba de reinicio; cinco corridas con trazas y costo |
| Documentación y despliegue | 15 % | README con diagrama, documentos vinculados, arranque con un comando verificado en clon limpio |
| Entorno y estándares | 10 % | Python 3.12 declarado, dependencias fijadas, `.env.example` completo |

Objetivo: superar el 90 %.

## Lista de verificación final

- [ ] Clon en limpio en otra carpeta y arranque con un solo comando.
- [ ] Sin secretos en el código ni en el historial (`check_secrets.py --history`).
- [ ] Diagrama del grafo en el README, generado desde el grafo compilado.
- [ ] Trazas de las cinco pruebas visibles en el repositorio, sin datos sensibles.
- [ ] Python 3.12 declarado y respetado.
