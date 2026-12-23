# Capa LLM

Código en `src/ops_platform/llm/`. Resuelve dos necesidades distintas con una política común de reintentos y respaldo.

| Necesidad | Componente | Uso |
|---|---|---|
| Texto libre con streaming | `LLMManager` | Respuestas que se muestran a medida que llegan |
| Salida estructurada y validada | `build_structured_chain` | Decisiones del supervisor, extracción de datos, clasificaciones |

## Política de resiliencia

El proveedor principal es OpenAI y el respaldo es Anthropic. El respaldo es opcional: se activa solo si `LLM_FALLBACK_CHAIN` lo incluye y existen `ANTHROPIC_API_KEY` y `ANTHROPIC_MODEL`. Si falta alguno, se registra una advertencia al arrancar y el sistema continúa solo con OpenAI.

1. Cada proveedor se intenta hasta `LLM_MAX_ATTEMPTS` veces (3 por defecto), con espera creciente.
2. Se reintentan los errores transitorios: límite de tasa, fallos de red o timeout, y respuestas 5xx. En las cadenas estructuradas también se reintenta la salida inválida (JSON mal formado o datos que no cumplen el esquema).
3. Un error de autenticación no se reintenta, porque fallaría igual. Pasa directamente al respaldo.
4. Agotados los intentos, se pasa al siguiente proveedor. Si todos fallan, se lanza `ProviderUnavailableError` con el detalle de cada fallo.
5. Los errores de programación (un `KeyError`, por ejemplo) no activan el respaldo, para no ocultar defectos.

La temperatura no se envía por defecto y rige la del modelo: algunos modelos, como `gpt-6-luna`, rechazan cualquier valor distinto del suyo. Se puede fijar con `LLM_TEMPERATURE` o por consulta con `GenerationParams.temperature`.

Los clientes de los SDK se crean con `max_retries=0` y un timeout explícito (`LLM_TIMEOUT_SECONDS`). Así `LLM_MAX_ATTEMPTS` es el número real de intentos y no se multiplica con los reintentos internos de cada SDK.

### Streaming

Si el proveedor falla antes de entregar el primer fragmento, se reintenta o se pasa al respaldo sin que el cliente note nada. Si falla después de entregar texto, el error se propaga: reintentar duplicaría el contenido ya enviado.

### Trazabilidad

Cada llamada deja un `CallInfo`: proveedor que respondió, número de intentos, si se usó el respaldo y la lista de fallos. La capa de observabilidad lo incorporará a los spans de Phoenix.

## Salida estructurada

`build_structured_chain(schema, prompt, settings)` compone `prompt | modelo.with_structured_output(schema)` y le aplica la misma política. El resultado es siempre una instancia validada del modelo Pydantic indicado; si el modelo devuelve datos que lo incumplen, el intento se repite.

## Proveedores

Cada proveedor es una clase que hereda de `BaseLLMClient`. Los errores del SDK se traducen a excepciones propias (`LLMRateLimitError`, `LLMConnectionError`, `LLMServerError`, `LLMAuthError`), cada una con un código estable que la API entrega a la interfaz. Para añadir un proveedor se crea su clase, se declaran los errores de su SDK y se agrega a la cadena en `LLMManager.from_settings`.

## Pruebas

Las pruebas usan proveedores y modelos guionados: no consumen tokens ni requieren claves. Cubren los reintentos con espera creciente, el paso al respaldo tras tres fallos, la ausencia de reintento ante errores de autenticación, el corte a mitad de stream, el agotamiento de todos los proveedores, la traducción de errores de ambos SDK y los parámetros enviados a cada uno.
