# ADR 0003. Supervisor que propone y guardas que deciden

**Contexto.** Un LLM que orquesta puede saltarse pasos, repetir sin fin o inventar cifras.

**Decisión.** El Supervisor propone el siguiente agente con una rúbrica; `apply_guards` (código) impone el orden mínimo, los límites de revisiones y de pasos. Un validador en código rechaza fuentes no consultadas y cifras sin respaldo en las herramientas. El Analista solo se omite si el Supervisor lo declara innecesario *y* la investigación está completa.

**Consecuencias.** Más código que un prompt, pero comportamiento acotado y comprobable: las pruebas recorren el grafo real con un modelo guionado. La evidencia e2e mostró un caso (consulta de solo política) que obligó a añadir esa omisión.
