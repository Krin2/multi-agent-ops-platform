from types import SimpleNamespace

import pytest
from pinecone.exceptions import NotFoundException
from tests.conftest import make_settings

import ops_platform.rag.stores.pinecone_store as pinecone_module
from ops_platform.errors import ConfigurationError
from ops_platform.rag.models import Chunk
from ops_platform.rag.stores import ChromaStore, PineconeStore, build_stores
from ops_platform.rag.stores.chroma_store import decode_metadata, encode_metadata, to_chroma_where

PINECONE = {
    "pinecone_api_key": "clave-de-prueba",
    "pinecone_index_name": "indice-de-prueba",
    "pinecone_namespace": "espacio-de-prueba",
    "pinecone_cloud": "aws",
    "pinecone_region": "us-east-1",
}
CHROMA = {"chroma_host": "localhost", "chroma_collection": "coleccion-de-prueba"}


# --- selección de almacenes según VECTOR_BACKEND ---------------------------------------------


def test_default_backend_writes_to_pinecone_and_chroma():
    stores = build_stores(make_settings(**PINECONE, **CHROMA))
    assert [s.name for s in stores] == ["pinecone", "chroma"]


def test_chroma_backend_needs_no_pinecone_account():
    stores = build_stores(make_settings(vector_backend="chroma", **CHROMA))
    assert [s.name for s in stores] == ["chroma"]


def test_pinecone_only_backend_has_no_replica():
    stores = build_stores(make_settings(vector_backend="pinecone-only", **PINECONE))
    assert [s.name for s in stores] == ["pinecone"]


def test_missing_pinecone_settings_are_named_in_the_error():
    with pytest.raises(ConfigurationError, match="PINECONE_API_KEY"):
        build_stores(make_settings(**CHROMA))


# --- Chroma: metadata y filtros ---------------------------------------------------------------


def test_chroma_metadata_round_trips_lists():
    original = {"product": "Aroma", "tags": ["a", "b"], "page": 2, "vacía": []}
    encoded = encode_metadata(original)
    assert all(not isinstance(v, list) for v in encoded.values())
    assert decode_metadata(encoded) == original


def test_chroma_metadata_without_lists_adds_no_marker():
    assert encode_metadata({"k": "v"}) == {"k": "v"}


@pytest.mark.parametrize(
    ("where", "expected"),
    [
        (None, None),
        ({}, None),
        ({"category": "ventas"}, {"category": "ventas"}),
        (
            {"category": "ventas", "product": "P"},
            {"$and": [{"category": "ventas"}, {"product": "P"}]},
        ),
    ],
)
def test_where_filters_are_translated_for_chroma(where, expected):
    assert to_chroma_where(where) == expected


# --- Pinecone con un SDK simulado --------------------------------------------------------------


class FakeIndex:
    def __init__(self, *, missing_namespace=False):
        self.upserts, self.deleted, self.queries = [], [], []
        self.missing_namespace, self.closed = missing_namespace, False

    async def upsert(self, vectors, namespace):
        self.upserts.append((namespace, vectors))

    async def delete(self, delete_all, namespace):
        if self.missing_namespace:
            raise NotFoundException(status=404, reason="Namespace not found")
        self.deleted.append(namespace)

    async def describe_index_stats(self):
        return SimpleNamespace(namespaces={"espacio-de-prueba": SimpleNamespace(vector_count=7)})

    async def query(self, **kwargs):
        self.queries.append(kwargs)
        match = SimpleNamespace(
            id="a#0", score=0.9, metadata={"text": "contenido", "product": "P", "tags": ["x"]}
        )
        return SimpleNamespace(matches=[match])

    async def close(self):
        self.closed = True


class FakePinecone:
    exists = True
    dimension = 3
    index = FakeIndex()
    created: list[dict] = []

    def __init__(self, api_key):
        self.closed = False

    async def has_index(self, name):
        return self.exists

    async def create_index(self, **kwargs):
        type(self).created.append(kwargs)

    async def describe_index(self, name):
        return SimpleNamespace(
            status={"ready": True}, dimension=type(self).dimension, host="host.invalid"
        )

    def IndexAsyncio(self, host):  # noqa: N802 (imita el nombre del SDK)
        return type(self).index

    async def close(self):
        self.closed = True


@pytest.fixture
def fake_pinecone(monkeypatch):
    FakePinecone.exists, FakePinecone.dimension = True, 3
    FakePinecone.index, FakePinecone.created = FakeIndex(), []
    monkeypatch.setattr(pinecone_module, "PineconeAsyncio", FakePinecone)
    return FakePinecone


def store(**kwargs) -> PineconeStore:
    return PineconeStore(
        api_key="clave-de-prueba",
        index_name="indice-de-prueba",
        namespace="espacio-de-prueba",
        cloud="aws",
        region="us-east-1",
        **kwargs,
    )


async def test_pinecone_creates_the_index_when_missing(fake_pinecone):
    fake_pinecone.exists = False
    await store().ensure_ready(3)
    (created,) = fake_pinecone.created
    assert created["name"] == "indice-de-prueba" and created["dimension"] == 3
    assert created["metric"] == "cosine"


async def test_pinecone_rejects_an_index_with_another_dimension(fake_pinecone):
    fake_pinecone.dimension = 1536
    with pytest.raises(ConfigurationError, match="dimensión 1536"):
        await store().ensure_ready(3)


async def test_pinecone_upserts_in_batches_with_text_in_metadata(fake_pinecone):
    s = store(batch_size=2)
    await s.ensure_ready(3)
    chunks = [Chunk(id=f"c#{i}", text=f"texto {i}", metadata={"product": "P"}) for i in range(5)]
    await s.upsert(chunks, [[0.1, 0.2, 0.3]] * 5)
    sizes = [len(v) for _, v in fake_pinecone.index.upserts]
    assert sizes == [2, 2, 1]
    namespace, vectors = fake_pinecone.index.upserts[0]
    assert namespace == "espacio-de-prueba"
    assert vectors[0]["metadata"] == {"product": "P", "text": "texto 0"}


async def test_pinecone_reset_tolerates_a_missing_namespace(fake_pinecone):
    fake_pinecone.index = FakeIndex(missing_namespace=True)
    s = store()
    await s.ensure_ready(3)
    await s.reset()  # primera ingesta: no debe fallar


async def test_pinecone_query_rebuilds_chunks_without_the_text_in_metadata(fake_pinecone):
    s = store()
    await s.ensure_ready(3)
    (hit,) = await s.query([0.1, 0.2, 0.3], top_k=4, where={"product": "P"})
    assert (hit.id, hit.text, hit.score, hit.backend) == ("a#0", "contenido", 0.9, "pinecone")
    assert hit.metadata == {"product": "P", "tags": ["x"]}
    sent = fake_pinecone.index.queries[0]
    assert sent["top_k"] == 4 and sent["filter"] == {"product": "P"}
    assert sent["namespace"] == "espacio-de-prueba" and sent["include_metadata"] is True


async def test_pinecone_count_and_close(fake_pinecone):
    s = store()
    await s.ensure_ready(3)
    assert await s.count() == 7
    await s.aclose()
    assert fake_pinecone.index.closed


async def test_pinecone_requires_ensure_ready_first():
    with pytest.raises(RuntimeError, match="ensure_ready"):
        await store().count()


async def test_chroma_requires_ensure_ready_first():
    with pytest.raises(RuntimeError, match="ensure_ready"):
        await ChromaStore(host="x", port=1, collection="c").count()
