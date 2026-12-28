# Observabilidad

Las trazas van a **Arize Phoenix** por OpenTelemetry, con la instrumentación de OpenInference para
LangChain/LangGraph. Se activan definiendo `PHOENIX_COLLECTOR_ENDPOINT`; sin él, el sistema funciona
igual y no exporta nada.

## Qué se ve en una traza

Un job es **una traza** con un span raíz `job` y, debajo:

```text
job                       (id del job, usuario, rol, estado final, entrada y salida)
├─ supervisor             decisión del Supervisor y llamada al LLM
├─ research               agente investigador
│  ├─ llm (OpenAI)
│  └─ search_knowledge    la herramienta RAG, con consulta y fragmentos devueltos
├─ analyst                cálculos (calcular, estadisticas, analizar_sentimiento)
├─ synthesizer
└─ validator
```

Los atributos del span raíz son: `job.id`, `job.kind` (`run` o `resume`), `job.status`,
`user.id`, `user.role`, `session.id` (= id del job, agrupa ejecución y reanudación en Phoenix),
`input.value` y `output.value`. Un job fallido marca el span como `ERROR`.

Cada llamada al LLM y cada herramienta llevan además sus tokens, latencia y entradas/salidas, de
modo que el costo de un job se calcula en Phoenix a partir de los tokens.

## Privacidad

Las trazas identifican a la persona solo por `user.id` (un UUID) y su rol; **nunca por correo**.
Una prueba lo verifica. El texto de la consulta sí queda en `input.value`: es lo que se necesita
para depurar, así que no se debe poner información sensible en las consultas de una demo.

## Dónde mirar

- Phoenix UI: `http://localhost:6006` (con Docker Compose), proyecto `multi-agent-ops-platform`.
- Logs: JSON por línea, con claves y contraseñas redactadas (`logging_config.py`).
- Un job pausado por aprobación humana genera dos trazas con el mismo `session.id`: la ejecución
  hasta la pausa y la reanudación tras la decisión.