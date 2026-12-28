# ADR 0006. Aprobación humana con `interrupt()` y efecto en un nodo aparte

**Contexto.** Emitir una orden de compra tiene costo: no puede ocurrir sin una persona, ni dos veces.

**Decisión.** `propose_action` valida y calcula el costo en código; `approval` pausa con `interrupt()` y el checkpoint queda en Redis; `execute_action` es el único nodo con efecto y está separado porque LangGraph reejecuta el nodo interrumpido al reanudar. Solo un `true` explícito aprueba, y solo un admin puede enviar la decisión.

**Consecuencias.** La pausa sobrevive a reinicios del worker (probado con Redis real). Una respuesta ambigua cuenta como rechazo.
