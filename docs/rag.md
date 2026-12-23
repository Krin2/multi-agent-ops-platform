# RAG: base de conocimiento e ingesta

Código en `src/ops_platform/rag/`. Este documento cubre la ingesta; la recuperación híbrida y la degradación controlada se documentan junto con sus ramas.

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
