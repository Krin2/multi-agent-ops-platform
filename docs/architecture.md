# Arquitectura

Este documento describe la organización del código y las reglas de dependencia entre capas. El plan está en [PLAN.md](PLAN.md) y las decisiones en [adr](adr/README.md).

## Capas

El código vive en `src/ops_platform/`. Cada capa es un paquete con una responsabilidad única.

| Capa | Responsabilidad |
|---|---|
| `llm` | Proveedores de LLM y embeddings: clientes asíncronos, reintentos, respaldo y cadenas con salida validada ([detalle](llm-layer.md)) |
| `rag` | Ingesta, índices vectoriales, búsqueda híbrida, rerank y degradación controlada ([detalle](rag.md)) |
| `tools` | Herramientas de los agentes, con entradas y salidas validadas |
| `agents` | Supervisor, investigador, analista, sintetizador y validador |
| `graph` | Grafo de LangGraph, estado compartido y nodos de acción con aprobación humana |
| `auth` | Usuarios, roles, contraseñas y tokens |
| `infra` | Redis: estado de tareas, cola y checkpointer |
| `observability` | Trazas con Phoenix y OpenInference |
| `worker` | Proceso que consume la cola y ejecuta el grafo |
| `api` | API REST y archivos de la interfaz; encola tareas y consulta su estado |

Los módulos base `settings`, `errors`, `logging_config`, `retry` y `languages` (idiomas de salida y catálogo de textos del sistema) no dependen de ninguna capa y pueden importarse desde todas.

## Dependencias permitidas

> Otros diagramas: grafo de agentes en [agents.md](agents.md), ingesta y recuperación en [rag.md](rag.md). Índice en el [README](../README.md#diagramas).

```mermaid
graph TD
    api --> auth
    api --> infra
    api --> observability
    auth --> infra
    worker --> graph
    worker --> infra
    worker --> observability
    worker --> rag
    worker --> llm
    graph --> agents
    graph --> tools
    graph --> llm
    agents --> tools
    agents --> llm
    tools --> rag
    rag --> llm
```

Dos decisiones explican la forma del diagrama:

- **La API no ejecuta agentes.** Recibe la petición, la encola en Redis y devuelve un identificador. El worker, en otro proceso, ejecuta el grafo. Así la API sigue respondiendo mientras los agentes trabajan, y las tareas largas o fallidas no afectan su disponibilidad. Las operaciones de administración que usan el RAG (reindexar) también viajan por la cola.
- **El grafo recibe sus dependencias de infraestructura.** El checkpointer de Redis se inyecta al construir el grafo, por lo que `graph` no importa `infra`.

## Cómo se verifica

[tests/test_architecture.py](../tests/test_architecture.py) recorre los imports de cada paquete y falla si una capa importa otra que no le corresponde, o si aparece una capa sin declarar. Un cambio de arquitectura debe actualizar esa prueba y este documento en el mismo commit.

## Configuración

Toda la configuración se lee de variables de entorno mediante una única clase, `ops_platform.settings.Settings`. La plantilla [.env.example](../.env.example) lista todas las variables. Los nombres de modelos, índices y endpoints no están en el código: si falta una variable necesaria, el componente que la usa falla al arrancar con un mensaje que nombra la variable.

Las credenciales se mantienen como `SecretStr`, no aparecen en `repr` y el logger enmascara cualquier valor con forma de clave.
