# ADR 0005. Redis Stack para jobs, cola, usuarios y checkpoints

**Contexto.** El checkpointer de LangGraph para Redis necesita RediSearch y RedisJSON; mantener otra base solo para jobs y usuarios sumaría operación.

**Decisión.** Un único Redis Stack guarda el estado de jobs (hash con TTL), la cola, los usuarios y los checkpoints (`thread_id` = id del job).

**Consecuencias.** Un punto único de fallo en local; es aceptable para el alcance. Para producción se usaría Redis gestionado con persistencia y réplicas.
