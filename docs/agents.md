# Agentes y grafo

Un **Supervisor** coordina tres especialistas y un validador. Todo el flujo es asíncrono
(`ainvoke`/`astream`) y el estado compartido se tipa con `OrchestratorState`.

> El diagrama del grafo, generado desde el grafo compilado, está en el [README](../README.md#grafo-de-agentes). Índice de diagramas: [README](../README.md#diagramas).

```text
supervisor ─► research ─┐
     ▲        analyst ──┤ (todos vuelven al supervisor)
     │                  │
     └── validator ◄─ synthesizer ◄─ (supervisor decide "synthesize")
```

| Nodo | Rol | Herramientas |
|---|---|---|
| `supervisor` | Revisa cada aporte con una rúbrica y decide quién sigue. | — (salida estructurada `Decision`) |
| `research` | Consigue datos citando fuentes. No calcula. | `search_knowledge` (RAG híbrido), `search_web` (solo con `TAVILY_API_KEY`) |
| `analyst` | Calcula y clasifica sentimiento sobre lo investigado. No busca. | `calcular`, `estadisticas`, `analizar_sentimiento` |
| `synthesizer` | Redacta la respuesta con citas. | — |
| `validator` | Comprueba en código que las fuentes existen y que cada cifra tiene respaldo. | — |

## Garantías en código

El modelo propone y el código decide (`apply_guards`): no se puede sintetizar sin investigar y
analizar (salvo en consultas de solo datos o políticas: el Supervisor marca `analysis_needed=false` y,
si la investigación quedó `ok`, el Analista se omite), cada agente tiene `MAX_REVISIONS` reintentos, y el grafo se corta a los `MAX_STEPS` pasos.
El validador rechaza una respuesta con fuentes que nadie consultó o cifras que ninguna herramienta
produjo, o que **se contradice**: da por faltante un dato (ventas, stock, reseñas, política) mientras
usa fuentes de ese mismo tema; tras agotar los reintentos la entrega va marcada con una advertencia.
La contradicción se busca por oración, ignora los ids citados y no cuenta «faltan 103 unidades»
(una cuenta) ni una falta acotada a un período («sin datos del Q1 2026»).

## Conversaciones

Una repregunta (`conversation_id` en `POST /tasks`) comparte el hilo del checkpointer con las
anteriores. Los agentes siguen viendo solo la consulta actual, así que el supervisor, el
sintetizador y el proponente reciben además un resumen de los últimos turnos
(`conversation_context`). Los aportes y advertencias acumulados se reinician con cada consulta.
Detalles en [api.md](api.md#conversaciones).

## Herramienta `search_knowledge`

Envuelve al `HybridRetriever`. Entrada validada (`SearchKnowledgeInput`: consulta de 2 a 300
caracteres y categoría opcional) y salida JSON con `KnowledgeHit` (`id`, `title`, `content`, `score`).
El `id` es lo que se cita: `record_id` en los registros (`VEN-AROMA`) o la ruta del documento
(`policies/devoluciones-y-garantia`). Si el RAG no está disponible devuelve `ERROR: ...` y el
agente puede continuar o declarar el dato faltante.

## Resiliencia del LLM

`AgentModels` aplica el mismo contrato en todos los nodos: 3 intentos en OpenAI (errores
transitorios o salida inválida) y, si no alcanza, Anthropic con otros 3. En los nodos de una sola
llamada es una cadena LCEL (`with_resilience`); en los especialistas con herramientas, middleware de
`create_agent` (`ModelFallbackMiddleware` por fuera de `ModelRetryMiddleware`).

## Idioma de salida

`POST /tasks` recibe `language` (`es` o `en`); queda en el job y en el estado del grafo. Lo que
redacta el modelo (respuesta final y motivo de la orden) recibe el idioma en su prompt; los textos
fijos del sistema (advertencias, notas de la orden, errores del worker) salen del catálogo
`ops_platform/languages.py`, que `tests/test_languages.py` obliga a mantener completo. Los datos de
la base están en español: el sintetizador los traduce y conserva ids, cifras y nombres de producto.
Para añadir un idioma: una entrada en `LANGUAGES`, una traducción por clave en `MESSAGES` y el JSON
de la interfaz. Una tarea ya enviada conserva el idioma con el que se creó.

## Probar sin costo

`tests/fakes.py` y `tests/scenarios.py` guionan las respuestas del modelo; el grafo, las guardas, las
herramientas y el validador son los reales. Cubren el camino feliz, el rechazo con corrección, la
revisión agotada, el borrador inválido y el límite de pasos.

Para una consulta real: `python -m ops_platform.ask "¿Cuánto crecieron las ventas de la Aroma X?"`.
## Acción crítica con aprobación humana

Si la persona pide *ejecutar* una orden de reposición (no solo una recomendación), tras el validador
el grafo sigue `propose_action → approval → execute_action` (`agents/hitl.py`):

1. **`propose_action`**: el modelo propone producto y cantidad; el código valida que el producto
   exista en la base (acepta una abreviatura solo si identifica a un único producto: «Aroma X»), acota la cantidad (1–5000) y calcula el costo con el dato real. Si no es
   válida, termina sin pausar y lo informa.
2. **`approval`**: `interrupt()` pausa el grafo. El checkpoint queda en Redis y el job pasa a
   `WAITING_APPROVAL` con la propuesta. Solo un administrador la resuelve (`POST /tasks/{id}/approve`).
3. **`execute_action`**: único nodo con efecto secundario, separado a propósito de `approval` porque
   LangGraph reejecuta el nodo interrumpido al reanudar. Solo emite la orden si `approved` es
   exactamente `true`; cualquier otra respuesta cuenta como rechazo.

Verificado con Redis Stack real: el job se pausa, el worker "se reinicia" (otro checkpointer) y la
aprobación lo completa con la orden emitida.
