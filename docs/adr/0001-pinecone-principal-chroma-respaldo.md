# ADR 0001. Pinecone como base vectorial principal y Chroma de respaldo

**Contexto.** Se necesita un índice vectorial gestionado y, a la vez, que la plataforma siga respondiendo si ese servicio falla o no hay red.

**Decisión.** Pinecone atiende las consultas; tras 3 intentos fallidos se consulta Chroma, que recibe **los mismos datos** (la ingesta escribe en ambos, con un manifiesto con hash para ser idempotente). Un almacén caído se omite durante 30 s para no pagar 3 intentos por consulta. Modos: `pinecone`, `chroma`, `pinecone-only`.

**Consecuencias.** Un doble de escritura y un índice más que mantener, a cambio de disponibilidad. El resultado indica qué almacén respondió y si hubo degradación. Cubierto por pruebas y, para Pinecone y Chroma por separado, en vivo.
