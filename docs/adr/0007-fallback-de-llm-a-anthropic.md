# ADR 0007. Anthropic como respaldo del LLM

**Contexto.** Si OpenAI falla tras reintentar, la plataforma no debe quedar inutilizable.

**Decisión.** Cada llamada reintenta 3 veces en OpenAI (errores transitorios o salida inválida) y luego pasa a Anthropic con otros 3. Los errores de autenticación no se reintentan pero sí activan el respaldo. La interfaz de proveedor es extensible; el respaldo se activa solo si hay clave y modelo configurados.

**Consecuencias.** Cubierto con pruebas (nodos con y sin herramientas). **No se ha probado contra la API real de Anthropic** por falta de clave durante el desarrollo.
