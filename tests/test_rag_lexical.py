from datetime import UTC, datetime

from ops_platform.rag.chunk_store import ChunkStore, Manifest
from ops_platform.rag.lexical import BM25Index, LexicalSearch, tokenize
from ops_platform.rag.models import Chunk


def chunk(id: str, text: str, **meta) -> Chunk:
    return Chunk(id=id, text=text, metadata=meta)


CHUNKS = [
    chunk(
        "balanza",
        "La balanza tiene un plazo de reposición de 60 días.",
        product="B",
        category="stock",
    ),
    chunk(
        "molinillo",
        "El molinillo hace mucho ruido y el motor se calienta.",
        product="G",
        category="resena",
    ),
    chunk("termo", "El termo mantiene el café caliente doce horas.", product="T", category="stock"),
]


def test_tokenize_removes_accents_stopwords_and_plurals():
    assert tokenize("¿Cuántas Reseñas hay de las cafeteras?") == ["resena", "cafetera"]


def test_tokenize_keeps_numbers_and_normalizes_ciones():
    assert tokenize("Condiciones de pago a 30 días") == ["condicion", "pago", "30", "dia"]


def test_search_ranks_the_matching_chunk_first():
    hits = BM25Index(CHUNKS).search("ruido del motor del molinillo", top_k=3)
    assert hits[0].id == "molinillo" and hits[0].backend == "bm25"
    assert all(h.score > 0 for h in hits)


def test_search_is_insensitive_to_accents_and_plurals():
    hits = BM25Index(CHUNKS).search("reposicion de balanzas", top_k=1)
    assert hits[0].id == "balanza"


def test_search_applies_metadata_filters():
    index = BM25Index(CHUNKS)
    assert [h.id for h in index.search("caliente", 3, {"category": "stock"})] == ["termo"]
    assert index.search("caliente", 3, {"category": "resena"}) == []


def test_search_with_no_useful_tokens_or_no_chunks_returns_nothing():
    assert BM25Index(CHUNKS).search("¿y de la?", 3) == []
    assert BM25Index([]).search("balanza", 3) == []


def test_top_k_limits_results():
    assert len(BM25Index(CHUNKS).search("el la termo balanza molinillo", top_k=2)) == 2


def manifest(version: str) -> Manifest:
    return Manifest(
        version=version,
        embedding_model="m",
        dimension=3,
        chunk_count=1,
        created_at=datetime.now(UTC),
        stores={},
    )


async def test_lexical_search_rebuilds_when_a_new_ingestion_changes_the_manifest(tmp_path):
    store = ChunkStore(tmp_path)
    lexical = LexicalSearch(store)
    assert await lexical.search("balanza", 3) == []  # aún no hay ingesta

    await store.write([chunk("a", "informe de la balanza")], manifest("v1"))
    assert [h.id for h in await lexical.search("balanza", 3)] == ["a"]

    await store.write([chunk("b", "informe del termo")], manifest("v2 distinto"))
    assert await lexical.search("balanza", 3) == []
    assert [h.id for h in await lexical.search("termo", 3)] == ["b"]


def test_terms_present_in_most_documents_still_match():
    """Con el IDF clásico de BM25 estos términos puntúan <= 0 y se descartaban."""
    chunks = [chunk(f"c{i}", "producto de la tienda con garantía") for i in range(5)]
    chunks.append(chunk("distinto", "otro texto sin relación alguna"))
    hits = BM25Index(chunks).search("producto", top_k=10)
    assert len(hits) == 5 and all(h.score > 0 for h in hits)


def test_single_document_corpus_is_searchable():
    (hit,) = BM25Index([chunk("solo", "la balanza de café")]).search("balanza", top_k=3)
    assert hit.id == "solo" and hit.score > 0


def test_rarer_terms_weigh_more_and_repeats_saturate():
    chunks = [
        chunk("a", "balanza balanza balanza balanza balanza"),
        chunk("b", "balanza calibrada"),
        chunk("c", "termo común"),
        chunk("d", "termo común"),
    ]
    hits = BM25Index(chunks).search("balanza calibrada", top_k=4)
    assert hits[0].id == "b"  # el término raro y completo pesa más que una repetición
