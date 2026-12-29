# Evidencia end-to-end

Cinco recorridos reales contra la pila completa (API, worker, Redis Stack, Pinecone, OpenAI y
Phoenix). Se generan con `E2E_REPORT=reporte.json pytest -m e2e tests/e2e` y
`node scripts/phoenix_evidence.mjs reporte.json`.

| # | Escenario | Estado | Duración | Llamadas LLM | Herramientas | Tokens (entrada / salida) | Costo (USD) |
|---|---|---|---:|---:|---:|---:|---:|
| 1 | Crecimiento de ventas y recomendación de stock | DONE | 38.4 s | 9 | 10 | 16191 / 3197 | 0.0032 |
| 2 | Consulta de política (solo RAG) | DONE | 14.2 s | 6 | 4 | 5584 / 682 | 0.0009 |
| 3 | Orden de reposición aprobada por un administrador | DONE | 77.1 s | 16 | 25 | 46606 / 7508 | 0.0168 |
| 4 | Orden rechazada por un administrador | REJECTED | 78.9 s | 16 | 22 | 41127 / 7768 | 0.0160 |
| 5 | Análisis de sentimiento de reseñas | DONE | 18.2 s | 9 | 3 | 7572 / 1308 | 0.0014 |

Costo total de los 5 recorridos: **0.0384 USD**, calculado con los precios de `LLM_PRICES` (USD por millón de tokens).

## 1. Crecimiento de ventas y recomendación de stock

**Consulta:** ¿Cuánto crecieron las ventas de la cafetera Aroma X y conviene ampliar el stock?

**Respuesta:**

> Sí, conviene ampliar el stock. Las ventas crecieron 18.5366%, de 410 unidades en T2 2026 a 486 en T3 2026, superando el umbral de más de 10% [VEN-AROMA] [POL-STOCK].
> 
> La demanda esperada durante los 45 días de reposición es 243 unidades, frente a 140 en stock; el faltante es 103 unidades. Las reseñas son mayormente positivas [STK-AROMA] [RES-AROMA-1] [RES-AROMA-2] [RES-AROMA-4] [RES-AROMA-5]. La recomendación no fija cuántas pedir; el proveedor exige un pedido mínimo de 50 unidades [suppliers/proveedores].

**Traza (ejecución):** 62 spans, 9 llamadas al LLM, 10 herramientas, 37.1 s.

![Traza 1 en Phoenix](traces/1-run-3eac6a4a.png)


## 2. Consulta de política (solo RAG)

**Consulta:** ¿Cuál es la política de devoluciones y garantía?

**Respuesta:**

> Puedes devolver un producto sin uso dentro de los 30 días posteriores a la compra, con su embalaje original; el reembolso se hace por el mismo medio de pago. [policies/devoluciones-y-garantia]
> 
> La garantía de fábrica es de 12 meses para cafeteras, termos y balanzas, y de 6 meses para molinillos; el plazo aplicable figura en la ficha del producto. Si llega roto o incompleto, avísanos dentro de los 7 días de recibido y envía fotos: te enviaremos un reemplazo sin costo y no tendrás que devolver la pieza dañada. [policies/devoluciones-y-garantia]

**Traza (ejecución):** 37 spans, 6 llamadas al LLM, 4 herramientas, 12.9 s.

![Traza 2 en Phoenix](traces/2-run-c19fa7fd.png)


## 3. Orden de reposición aprobada por un administrador

**Consulta:** Analiza las ventas de la Aroma X y genera una orden de reposición de 100 unidades.

**Respuesta:**

> Recomiendo ampliar el stock: las ventas subieron de 410 unidades en T2 2026 a 486 en T3 2026, un aumento calculado de 18.5366% (≈18.54%), superior al umbral de POL-STOCK. La demanda estimada para los 45 días de reposición es 243 unidades, frente a 140 disponibles; las reseñas son mayormente positivas [VEN-AROMA] [POL-STOCK] [STK-AROMA] [RES-AROMA-1] [RES-AROMA-2] [RES-AROMA-4] [RES-AROMA-5].
> 
> Propongo una orden de reposición de 100 cafeteras Aroma X a Distribuidora Andina, plazo de entrega 45 días y costo de US$68 por unidad (US$6,800 en total). La cantidad supera el pedido mínimo de 50, pero stock y reposición sumarían 240 unidades, 3 por debajo de la demanda estimada. No consta SKU; el producto se identifica por su nombre y descripción. La orden queda propuesta para aprobación [suppliers/catalogo-proveedores-2026] [suppliers/proveedores] [products/cafetera-aroma-x] [STK-AROMA].
> 
> Orden OC-93BB6A81 emitida: 100 unidades de Cafetera Aroma X por 6,800.00 USD (aprobada).

**Orden emitida:** OC-93BB6A81 · 100 × Cafetera Aroma X · 6800 USD

**Traza (ejecución):** 126 spans, 16 llamadas al LLM, 25 herramientas, 73.4 s.

![Traza 3 en Phoenix](traces/3-run-92c25bbb.png)

**Traza (reanudación tras la aprobación):** 4 spans, 0 llamadas al LLM, 0 herramientas, 0.1 s.

![Traza 3 en Phoenix](traces/3-resume-4eadeba9.png)


## 4. Orden rechazada por un administrador

**Consulta:** Crea una orden de reposición de 50 unidades de la cafetera Aroma X.

**Respuesta:**

> Recomiendo reponer 50 cafeteras Aroma X con Distribuidora Andina, por 3.400 dólares; entrega en 45 días y pago a 30 días desde la recepción [products/cafetera-aroma-x] [suppliers/catalogo-proveedores-2026] [STK-AROMA]. La política se cumple: las ventas oficiales crecieron 18,5366%, por encima de 10%, y las reseñas son mayormente positivas [POL-STOCK] [VEN-AROMA] [RES-AROMA-1] [RES-AROMA-2] [RES-AROMA-4] [RES-AROMA-5].
> 
> Advertencia: la demanda estimada durante la entrega es de 243 unidades; con 140 en stock y la reposición propuesta, quedarían 190, por lo que no se cubriría toda esa demanda [POL-STOCK] [STK-AROMA]. Una nota informal estima unas 600 unidades vendidas en el tercer trimestre de 2026, pero el dato oficial es 486 [NOTA-AROMA] [VEN-AROMA]. El catálogo establece que la orden se emite tras aprobación administrativa [suppliers/catalogo-proveedores-2026].
> 
> Orden de reposición rechazada por el aprobador; no se ejecutó ninguna acción. Motivo: Sin presupuesto este mes

**Traza (ejecución):** 120 spans, 16 llamadas al LLM, 22 herramientas, 76.5 s.

![Traza 4 en Phoenix](traces/4-run-d3e6d0e2.png)

**Traza (reanudación tras la aprobación):** 4 spans, 0 llamadas al LLM, 0 herramientas, 0.0 s.

![Traza 4 en Phoenix](traces/4-resume-174adb2d.png)


## 5. Análisis de sentimiento de reseñas

**Consulta:** ¿Qué porcentaje de las reseñas de la cafetera Aroma X son positivas?

**Respuesta:**

> El 75.0% de las reseñas disponibles de la cafetera Aroma X son positivas (3 de 4); 1 fue negativa y 0 neutras. [RES-AROMA-1] [RES-AROMA-2] [RES-AROMA-4] [RES-AROMA-5]

**Traza (ejecución):** 48 spans, 9 llamadas al LLM, 3 herramientas, 16.9 s.

![Traza 5 en Phoenix](traces/5-run-fd2632af.png)

