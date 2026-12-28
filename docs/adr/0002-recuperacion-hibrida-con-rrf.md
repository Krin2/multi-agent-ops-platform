# ADR 0002. Recuperación híbrida: BM25 + vectores con fusión por rango

**Contexto.** Las consultas mezclan nombres exactos (SKU, ids) y lenguaje natural; ninguna técnica sola cubre ambos casos, y si fallan los embeddings no debería caer la búsqueda.

**Decisión.** BM25 propio (IDF no negativo) y búsqueda vectorial se fusionan con RRF, sin comparar puntuaciones de escalas distintas. Rerank opcional con Pinecone. Si fallan los embeddings, responde solo BM25 marcando `degraded`.

**Consecuencias.** En un corpus pequeño (33 fragmentos) el híbrido **no** supera al vectorial (ver tabla en [rag.md](../rag.md)); se conserva por la tolerancia a fallos y porque la ventaja debería aparecer con más datos. Se midió y se documentó en lugar de asumirla.
