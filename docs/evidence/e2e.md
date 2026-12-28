# Evidencia end-to-end

Cinco recorridos reales contra la pila completa (API, worker, Redis Stack, Pinecone, OpenAI y
Phoenix). Se generan con `E2E_REPORT=reporte.json pytest -m e2e tests/e2e` y
`node scripts/phoenix_evidence.mjs reporte.json`.

| # | Escenario | Estado | Duración | Llamadas LLM | Herramientas | Tokens (entrada / salida) |
|---|---|---|---:|---:|---:|---:|
| 1 | Crecimiento de ventas y recomendación de stock | DONE | 36.3 s | 10 | 9 | 16719 / 2925 |
| 2 | Consulta de política (solo RAG) | DONE | 16.2 s | 6 | 4 | 5725 / 846 |
| 3 | Orden de reposición aprobada por un administrador | DONE | 42.5 s | 10 | 11 | 17969 / 3956 |
| 4 | Orden rechazada por un administrador | REJECTED | 70.9 s | 14 | 17 | 32205 / 7253 |
| 5 | Análisis de sentimiento de reseñas | DONE | 68.6 s | 25 | 11 | 32842 / 5601 |

## 1. Crecimiento de ventas y recomendación de stock

**Consulta:** ¿Cuánto crecieron las ventas de la cafetera Aroma X y conviene ampliar el stock?

**Respuesta:**

> Conviene ampliar el stock: las ventas crecieron 18.5366%, de 410 a 486 unidades entre el segundo y el tercer trimestre de 2026, por encima del umbral de 10% [VEN-AROMA] [POL-STOCK].
> 
> La demanda esperada durante el plazo de reposición de 45 días es de 243 unidades, frente a 140 en stock; faltan 103 para cubrirla [POL-STOCK] [STK-AROMA]. Las reseñas disponibles son mayormente positivas [RES-AROMA-1] [RES-AROMA-2] [RES-AROMA-5] [RES-AROMA-4].

**Traza (ejecución):** 62 spans, 10 llamadas al LLM, 9 herramientas, 35.0 s.

![Traza 1 en Phoenix](traces/1-run-3e3efb36.png)


## 2. Consulta de política (solo RAG)

**Consulta:** ¿Cuál es la política de devoluciones y garantía?

**Respuesta:**

> Se aceptan devoluciones de productos sin uso dentro de los 30 días posteriores a la compra, con el embalaje original; el reembolso se realiza por el mismo medio de pago. [policies/devoluciones-y-garantia]
> 
> La garantía de fábrica es de 12 meses para cafeteras, termos y balanzas, y de 6 meses para molinillos. Si el producto llega roto o incompleto, avisa dentro de los 7 días desde la recepción y aporta fotos: se envía un reemplazo sin costo y no hace falta devolver la pieza dañada. El soporte tiene como objetivo responder inicialmente en 48 horas hábiles. [policies/devoluciones-y-garantia]

**Traza (ejecución):** 37 spans, 6 llamadas al LLM, 4 herramientas, 14.7 s.

![Traza 2 en Phoenix](traces/2-run-34ee1982.png)


## 3. Orden de reposición aprobada por un administrador

**Consulta:** Analiza las ventas de la Aroma X y genera una orden de reposición de 100 unidades.

**Respuesta:**

> Conclusión: recomiendo emitir una orden propuesta de 100 unidades de Aroma X a Distribuidora Andina. Las ventas subieron de 410 a 486 unidades entre los dos últimos trimestres, un crecimiento de 18.5366%; se cumplen los criterios de reposición de la política [VEN-AROMA] [POL-STOCK].
> 
> La demanda estimada para los 45 días de reposición es 243 unidades, frente a un stock actual de 140; la orden propuesta quedaría 3 unidades por debajo de la brecha calculada [STK-AROMA] [POL-STOCK]. Las reseñas son mayormente positivas [RES-AROMA-1] [RES-AROMA-2] [RES-AROMA-4] [RES-AROMA-5].
> 
> Proveedor: Distribuidora Andina; entrega en 45 días y pago a 30 días desde la recepción [suppliers/proveedores] [suppliers/catalogo-proveedores-2026]. La política respalda ampliar stock, pero no define el tamaño del pedido.
> 
> Orden OC-DA69D4A5 emitida: 100 unidades de Cafetera Aroma X por 6,800.00 USD (aprobada).

**Orden emitida:** OC-DA69D4A5 · 100 × Cafetera Aroma X · 6800 USD

**Traza (ejecución):** 72 spans, 10 llamadas al LLM, 11 herramientas, 39.9 s.

![Traza 3 en Phoenix](traces/3-run-749ec670.png)

**Traza (reanudación tras la aprobación):** 4 spans, 0 llamadas al LLM, 0 herramientas, 0.1 s.

![Traza 3 en Phoenix](traces/3-resume-23f1722d.png)


## 4. Orden rechazada por un administrador

**Consulta:** Crea una orden de reposición de 50 unidades de la cafetera Aroma X.

**Respuesta:**

> Propongo aprobar la reposición de 50 cafeteras Aroma X a Distribuidora Andina (ventas@andina.example). Cumple el pedido mínimo de 50 unidades; el costo documentado es 3.400 dólares y el plazo, 45 días [VEN-AROMA] [suppliers/catalogo-proveedores-2026]. La orden debe pasar por aprobación administrativa antes de emitirse [policies/reposicion-de-stock].
> 
> Advertencia: no se encontró el SKU del producto [STK-AROMA]. Además, hay información contradictoria sobre la evaluación de conveniencia: constan ventas oficiales y reseñas [POL-STOCK] [RES-AROMA-1] [RES-AROMA-2] [RES-AROMA-4] [RES-AROMA-5], pero el análisis indica que esos datos faltan.
> 
> Orden de reposición rechazada por el aprobador; no se ejecutó ninguna acción. Motivo: Sin presupuesto este mes

**Traza (ejecución):** 99 spans, 14 llamadas al LLM, 17 herramientas, 67.0 s.

![Traza 4 en Phoenix](traces/4-run-dcf95ad6.png)

**Traza (reanudación tras la aprobación):** 4 spans, 0 llamadas al LLM, 0 herramientas, 0.0 s.

![Traza 4 en Phoenix](traces/4-resume-5e5bfa44.png)


## 5. Análisis de sentimiento de reseñas

**Consulta:** ¿Qué porcentaje de las reseñas de la cafetera Aroma X son positivas?

**Respuesta:**

> El 75.0% de las cuatro reseñas consultadas se clasifican como positivas [RES-AROMA-1] [RES-AROMA-2] [RES-AROMA-4] [RES-AROMA-5]. Los documentos no incluyen etiquetas de sentimiento; el porcentaje se basa en la clasificación de las reseñas proporcionadas.

**Traza (ejecución):** 124 spans, 25 llamadas al LLM, 11 herramientas, 67.5 s.

![Traza 5 en Phoenix](traces/5-run-05543094.png)

