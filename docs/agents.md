# Agentes y grafo

Un **Supervisor** coordina tres especialistas y un validador. Todo el flujo es asíncrono
(`ainvoke`/`astream`) y el estado compartido se tipa con `OrchestratorState`.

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
analizar, cada agente tiene `MAX_REVISIONS` reintentos, y el grafo se corta a los `MAX_STEPS` pasos.
El validador rechaza una respuesta con fuentes que nadie consultó o cifras que ninguna herramienta
produjo; tras agotar los reintentos la entrega va marcada con una advertencia.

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

## Probar sin costo

`tests/fakes.py` y `tests/scenarios.py` guionan las respuestas del modelo; el grafo, las guardas, las
herramientas y el validador son los reales. Cubren el camino feliz, el rechazo con corrección, la
revisión agotada, el borrador inválido y el límite de pasos.

Para una consulta real: `python -m ops_platform.ask "¿Cuánto crecieron las ventas de la Aroma X?"`.