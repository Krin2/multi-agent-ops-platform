"""Integración contra un servidor Chroma real.

Se omite si no hay servidor. Para ejecutarla:

    docker run -d -p 18000:8000 chromadb/chroma
    $env:CHROMA_TEST_PORT = "18000"; pytest -m integration
"""

import os
from uuid import uuid4

import httpx
import pytest

from ops_platform.rag.models import Chunk
from ops_platform.rag.stores import ChromaStore

HOST = os.environ.get("CHROMA_TEST_HOST", "localhost")
PORT = int(os.environ.get("CHROMA_TEST_PORT", "8000"))


def server_is_up() -> bool:
    """Chroma responde a su heartbeat; otro servicio en el mismo puerto no cuenta."""
    try:
        reply = httpx.get(f"http://{HOST}:{PORT}/api/v2/heartbeat", timeout=1)
    except httpx.HTTPError:
        return False
    return reply.status_code == 200


pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not server_is_up(), reason=f"No hay Chroma en {HOST}:{PORT}"),
]


@pytest.fixture
async def store():
    s = ChromaStore(host=HOST, port=PORT, collection=f"test-{uuid4().hex[:8]}")
    await s.ensure_ready(3)
    yield s
    await s._client.delete_collection(s.collection_name)
    await s.aclose()


CHUNKS = [
    Chunk(
        id="a#0",
        text="cafetera",
        metadata={"product": "Aroma", "category": "ventas", "tags": ["x", "y"]},
    ),
    Chunk(
        id="b#0", text="molinillo", metadata={"product": "Grano", "category": "ventas", "page": 2}
    ),
    Chunk(id="c#0", text="termo", metadata={"product": "Termo", "category": "stock"}),
]
VECTORS = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]


async def test_upsert_count_and_nearest_neighbour(store):
    await store.upsert(CHUNKS, VECTORS)
    assert await store.count() == 3
    hits = await store.query([1.0, 0.05, 0.0], top_k=2)
    assert [h.id for h in hits] == ["a#0", "b#0"]
    assert hits[0].score > hits[1].score and hits[0].score > 0.9
    assert hits[0].text == "cafetera" and hits[0].backend == "chroma"
    assert hits[0].metadata["tags"] == ["x", "y"]  # las listas sobreviven al viaje de ida y vuelta


async def test_filters_with_one_and_several_conditions(store):
    await store.upsert(CHUNKS, VECTORS)
    only_stock = await store.query([1.0, 0.0, 0.0], top_k=3, where={"category": "stock"})
    assert [h.id for h in only_stock] == ["c#0"]
    both = await store.query(
        [1.0, 0.0, 0.0], top_k=3, where={"category": "ventas", "product": "Grano"}
    )
    assert [h.id for h in both] == ["b#0"]


async def test_upsert_is_idempotent_and_reset_empties_the_collection(store):
    await store.upsert(CHUNKS, VECTORS)
    await store.upsert(CHUNKS, VECTORS)
    assert await store.count() == 3
    await store.reset()
    assert await store.count() == 0
    await store.upsert(CHUNKS[:1], VECTORS[:1])
    assert await store.count() == 1
