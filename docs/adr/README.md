# Decisiones de arquitectura

Cada decisión explica el contexto, qué se eligió y qué consecuencias tiene, incluidas las limitaciones.

| # | Decisión |
|---|---|
| 0001 | [Pinecone como base vectorial principal y Chroma de respaldo](0001-pinecone-principal-chroma-respaldo.md) |
| 0002 | [Recuperación híbrida: BM25 + vectores con fusión por rango](0002-recuperacion-hibrida-con-rrf.md) |
| 0003 | [Supervisor que propone y guardas que deciden](0003-supervisor-con-guardas-en-codigo.md) |
| 0004 | [La API solo encola; un worker separado ejecuta los agentes](0004-api-encola-worker-ejecuta.md) |
| 0005 | [Redis Stack para jobs, cola, usuarios y checkpoints](0005-redis-stack-para-estado-cola-y-checkpoints.md) |
| 0006 | [Aprobación humana con `interrupt()` y efecto en un nodo aparte](0006-aprobacion-humana-con-interrupt.md) |
| 0007 | [Anthropic como respaldo del LLM](0007-fallback-de-llm-a-anthropic.md) |
| 0008 | [Interfaz en HTML, CSS y JavaScript sin paso de build](0008-interfaz-sin-build.md) |
