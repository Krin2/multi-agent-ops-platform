# RAG: base de conocimiento e ingesta

Código en `src/ops_platform/rag/`. Este documento cubre la ingesta y la recuperación; la degradación controlada ante fallos de Pinecone o de los embeddings se documenta junto con su rama.

## Base de conocimiento

Los documentos fuente viven en `data/knowledge/` (ficticios, de una tienda de cafeteras y accesorios). La carpeta de primer nivel define la categoría por defecto.

| Carpeta | Formato | Contenido |
|---|---|---|
| `products/` | Markdown | Fichas y preguntas frecuentes de cuatro productos |
| `policies/` | Markdown | Proceso de reposición, devoluciones y garantía |
| `suppliers/` | Markdown y PDF | Proveedores, plazos y catálogo 2026 |
| `records/` | JSON | Ventas trimestrales, stock y costos, reseñas, una nota informal y el criterio de reposición |

Los registros incluyen a propósito una discrepancia: una estimación informal de ventas que contradice la cifra oficial de facturación. El sistema debe preferir el dato oficial y mencionar la diferencia.

Los Markdown admiten una cabecera opcional entre líneas `---` con pares `clave: valor` (por ejemplo `product` y `tags`), que pasa a la metadata de cada fragmento y permite filtrar por producto.

## Flujo de ingesta

> Índice de todos los diagramas del proyecto: [README](../README.md#diagramas).

```mermaid
graph LR
    A[data/knowledge] --> B[Loaders md, pdf, json]
    B --> C[Chunking por tokens]
    C --> D[Embeddings OpenAI]
    D --> E[Pinecone]
    D --> F[Chroma]
    C --> G[data/index: chunks y manifiesto]
```

1. **Carga.** Un loader por formato. Los PDF registran dónde empieza cada página y las páginas sin texto se omiten.
2. **Chunking.** Divisor recursivo medido en tokens (600 con solape de 80). Los fragmentos de menos de 200 tokens se fusionan con su vecino hasta un máximo de 800. Cada fragmento lleva `chunk_id` (`<doc_id>#<posición>`), `chunk_index`, `section` y, en PDF, `page`.
3. **Embeddings.** Se calculan una sola vez, en lotes y con reintentos.
4. **Escritura.** El mismo conjunto de vectores se escribe en todos los almacenes configurados, de forma concurrente.
5. **Registro local.** Los fragmentos y un manifiesto se guardan en `data/index/`, con independencia del resultado de los almacenes.

## Decisiones

- **Escritura en dos almacenes.** Con `VECTOR_BACKEND=pinecone`, la ingesta escribe en Pinecone y en Chroma. Chroma es la réplica que atiende las consultas si Pinecone deja de responder. Como los vectores se calculan una vez, la réplica no cuesta una segunda llamada a la API de embeddings.
- **Cada almacén es independiente.** Si uno falla tras tres intentos, el otro se completa y el manifiesto registra el estado de cada uno. Si fallan todos, la ingesta termina con error, pero los fragmentos locales quedan guardados.
- **Idempotencia.** Los ids son deterministas y el manifiesto guarda un hash del contenido, la metadata y el modelo de embeddings. Si nada cambió y todos los almacenes estaban al día, la ingesta no hace nada. Una ingesta parcial nunca se da por buena: la siguiente ejecución reintenta.
- **Reconstrucción completa.** Cada ingesta vacía los almacenes antes de escribir, de modo que reflejan exactamente los documentos fuente y no quedan fragmentos de archivos borrados.
- **Almacén local de fragmentos.** Es la fuente del índice léxico (BM25) y no depende de ninguna base vectorial.
- **Clientes asíncronos.** Pinecone usa su cliente `asyncio` oficial y Chroma funciona como servidor con cliente HTTP asíncrono. La lectura de archivos y el chunking, que son síncronos, se ejecutan en un hilo aparte para no bloquear el event loop.

### Modos de base vectorial

| `VECTOR_BACKEND` | Escribe en | Uso |
|---|---|---|
| `pinecone` (por defecto) | Pinecone y Chroma | Producción con respaldo |
| `chroma` | Chroma | Sin cuenta de Pinecone |
| `pinecone-only` | Pinecone | Sin respaldo |

### Diferencias entre almacenes

Chroma no admite listas en la metadata: se guardan unidas con `|` y se restauran al leer. Los filtros se limitan a igualdad (por ejemplo `category` o `product`), el subconjunto común a ambos. Las puntuaciones solo son comparables dentro del mismo almacén.

## Uso

```powershell
python -m ops_platform.rag.cli ingest            # indexa data/knowledge
python -m ops_platform.rag.cli ingest --force    # reindexa aunque no haya cambios
python -m ops_platform.rag.cli status            # manifiesto de la última ingesta
```

El código de salida es 0 si todos los almacenes quedaron al día, 2 si la ingesta fue parcial y 1 ante un error.

Para regenerar el PDF de ejemplo: `python scripts/make_supplier_catalog.py`.

## Pruebas

Las pruebas unitarias usan loaders, embeddings y almacenes simulados, sin red ni claves. Una prueba de integración (`pytest -m integration`) ejercita el almacén de Chroma contra un servidor real y se omite sola si no hay uno disponible:

```powershell
docker run -d -p 18000:8000 chromadb/chroma
$env:CHROMA_TEST_PORT = "18000"
python -m pytest -m integration
```

El adaptador de Pinecone se prueba contra un SDK simulado; no se ejecutó contra el servicio real.

## Recuperación

`HybridRetriever` combina dos ramas que se ejecutan en paralelo y fusiona sus resultados.

```mermaid
graph LR
    Q[Consulta] --> L[BM25 sobre data/index]
    Q --> E[Embedding de la consulta] --> V[Búsqueda vectorial]
    L --> F[Fusión por rango RRF]
    V --> F
    F --> R{Rerank<br/>opcional}
    R --> T[Top-k]
```

- **Rama léxica.** BM25 propio sobre los chunks guardados por la ingesta, con normalización de acentos y plurales y sin palabras vacías. Usa el IDF no negativo de Lucene: el clásico se vuelve negativo para términos presentes en más de la mitad de los documentos y, en corpus pequeños, descartaba aciertos legítimos. El índice se reconstruye solo cuando una ingesta nueva cambia el manifiesto.
- **Rama vectorial.** Embedding de la consulta y búsqueda en el almacén principal, con filtros de igualdad sobre la metadata (`category`, `product`).
- **Fusión.** Reciprocal Rank Fusion: cada chunk suma `peso / (60 + posición)` por cada ranking donde aparece. Se eligió sobre un promedio ponderado de puntuaciones porque las de BM25 y de similitud coseno no son comparables entre sí.
- **Rerank (opcional).** El servicio de inferencia de Pinecone reordena los diez mejores candidatos fusionados. Está desactivado por defecto (`RERANK_ENABLED=false`) porque consume la cuota del plan gratuito y añade latencia. Si falla o la cuota se agota, el recuperador conserva el orden de la fusión y lo indica en `SearchResult.degraded`.

Cada resultado (`SearchResult`) informa del modo usado, si se aplicó rerank y si hubo degradación, para que las trazas y la API puedan mostrarlo.

## Evaluación

`data/eval/gold.json` contiene 25 preguntas con los chunks que las responden. Una prueba comprueba que todos los ids existan en el corpus real, de modo que un cambio en los documentos o en el chunking que deje obsoleta una pregunta falla en las pruebas.

```powershell
python -m ops_platform.rag.cli evaluate            # BM25, vectorial e híbrido
python -m ops_platform.rag.cli evaluate --rerank   # añade híbrido + rerank (consume cuota)
```

Resultado con `text-embedding-3-small` y Pinecone (top-4, 25 preguntas):

| Configuración | Hit@4 | Recall@4 | Precision@4 | MRR | nDCG@4 | Latencia media |
|---|---:|---:|---:|---:|---:|---:|
| BM25 (léxico) | 0,92 | 0,92 | 0,28 | 0,86 | 0,88 | 1 ms |
| Vectorial | 0,96 | 0,94 | 0,28 | 0,89 | 0,89 | 715 ms |
| Híbrido (RRF) | 0,92 | 0,92 | 0,28 | 0,88 | 0,89 | 562 ms |
| Híbrido + rerank | 0,92 | 0,92 | 0,28 | 0,92 | 0,92 | 981 ms |

Lectura de los resultados:

- **La precisión de 0,28 no es una debilidad.** La mayoría de las preguntas tienen un único chunk relevante, así que con k = 4 el máximo alcanzable ronda 0,26 a 0,28.
- **Con este corpus, el híbrido no supera al vectorial.** Son 33 chunks y 25 preguntas: las diferencias de unas centésimas equivalen a una pregunta y no son estadísticamente concluyentes. La ventaja esperada del híbrido (nombres propios, códigos y cifras exactas) aparecerá con un corpus mayor.
- **El rerank mejora el orden** (MRR 0,92 frente a 0,88) y es la configuración con mejor ranking, a cambio de unos 420 ms más y de consumir cuota. Por eso es opcional.
- **Las dos preguntas sin acierto son comparativas** ("¿qué producto tiene las ventas en caída?", "¿qué producto crece más rápido?"). No se responden recuperando un fragmento, sino comparando las ventas de varios productos: es trabajo del agente analista, no del recuperador.
- La BM25 es casi instantánea, lo que la hace útil como respaldo cuando fallan los embeddings.
## Resiliencia de la recuperación

`ResilientVectorSearch` (`rag/resilience.py`) envuelve la rama vectorial:

| Fallo | Comportamiento |
|---|---|
| Pinecone falla | 3 intentos con espera exponencial; después consulta Chroma (mismos datos). El resultado indica `degraded=True` y el almacén que respondió. |
| Almacén caído | Se omite durante un periodo de enfriamiento (30 s) para no pagar 3 intentos en cada consulta; luego se reintenta y se vuelve a preparar. |
| Error de configuración | No se reintenta (`ConfigurationError`). |
| Embeddings no disponibles | En modo `hybrid` la búsqueda responde solo con BM25 (`degraded=True`, nota `vector_unavailable`). En modo `vector` se propaga el error. |
| Todos los almacenes caídos | `ProviderUnavailableError`; en `hybrid` degrada a BM25. |

Verificado en vivo: con una clave de OpenAI inválida la búsqueda híbrida devuelve resultados BM25 marcados como degradados.
