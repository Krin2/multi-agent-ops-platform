# ADR 0004. La API solo encola; un worker separado ejecuta los agentes

**Contexto.** Una ejecución dura decenas de segundos y llama a proveedores externos: dentro del proceso web bloquearía conexiones y no sobreviviría a un reinicio.

**Decisión.** `POST /tasks` valida, crea el job en Redis y lo encola (LPUSH/BRPOP); el worker lo ejecuta con timeout, latido y transiciones atómicas. El cliente consulta por `GET /tasks/{id}`.

**Consecuencias.** Un proceso más y un estado compartido, a cambio de una API siempre ágil, workers escalables y jobs que nunca quedan colgados: un worker caído se detecta por falta de latido.
