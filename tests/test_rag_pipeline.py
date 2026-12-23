from collections.abc import Sequence

import pytest
from langchain_core.documents import Document

from ops_platform.errors import ConfigurationError, ProviderUnavailableError
from ops_platform.rag.chunk_store import ChunkStore
from ops_platform.rag.models import Chunk
from ops_platform.rag.pipeline import IngestError, IngestPipeline, corpus_version


class FakeLoader:
    def __init__(self, texts: dict[str, str]):
        self.texts = texts

    def load(self) -> list[Document]:
        return [
            Document(
                page_content=text,
                metadata={"doc_id": doc_id, "source": f"{doc_id}.md", "category": "test"},
            )
            for doc_id, text in self.texts.items()
        ]


class FakeEmbedder:
    model = "modelo-de-prueba"

    def __init__(self):
        self.calls = 0

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls += 1
        return [[float(len(t)), 1.0, 0.0] for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        return [float(len(text)), 1.0, 0.0]


class FakeStore:
    def __init__(self, name: str, *, fail: Exception | None = None, fail_times: int = 0):
        self.name = name
        self.fail, self.fail_times = fail, fail_times
        self.items: dict[str, Chunk] = {}
        self.ready_calls = self.resets = self.closed = 0

    async def ensure_ready(self, dimension: int) -> None:
        self.ready_calls += 1
        if self.fail is not None and (self.fail_times == 0 or self.ready_calls <= self.fail_times):
            raise self.fail

    async def reset(self) -> None:
        self.resets += 1
        self.items.clear()

    async def upsert(self, chunks, vectors) -> None:
        self.items.update({c.id: c for c in chunks})

    async def count(self) -> int:
        return len(self.items)

    async def query(self, vector, top_k, where=None):
        return []

    async def aclose(self) -> None:
        self.closed += 1


async def no_sleep(_: float) -> None:
    return None


def pipeline(tmp_path, stores, texts=None, embedder=None) -> IngestPipeline:
    return IngestPipeline(
        FakeLoader({"a": "Texto de A.", "b": "Texto de B."} if texts is None else texts),
        embedder or FakeEmbedder(),
        stores,
        ChunkStore(tmp_path / "index"),
        chunk_size=100,
        chunk_overlap=0,
        min_chunk_tokens=0,
        attempts=3,
        sleep=no_sleep,
    )


async def test_writes_the_same_chunks_to_every_store_and_saves_them_locally(tmp_path):
    primary, backup = FakeStore("pinecone"), FakeStore("chroma")
    p = pipeline(tmp_path, [primary, backup])
    report = await p.run()
    assert report.chunks == 2 and not report.skipped
    assert set(primary.items) == set(backup.items) == {"a#0", "b#0"}
    assert all(s.ok and s.count == 2 for s in report.stores.values())
    assert [c.id for c in await p.chunk_store.read_chunks()] == ["a#0", "b#0"]
    manifest = await p.chunk_store.read_manifest()
    assert manifest.version == report.version and manifest.dimension == 3
    assert manifest.embedding_model == "modelo-de-prueba"


async def test_embeddings_are_computed_once_for_all_stores(tmp_path):
    embedder = FakeEmbedder()
    await pipeline(tmp_path, [FakeStore("pinecone"), FakeStore("chroma")], embedder=embedder).run()
    assert embedder.calls == 1


async def test_unchanged_corpus_is_not_reindexed(tmp_path):
    store, embedder = FakeStore("pinecone"), FakeEmbedder()
    p = pipeline(tmp_path, [store], embedder=embedder)
    await p.run()
    again = await p.run()
    assert again.skipped and embedder.calls == 1 and store.resets == 1


async def test_force_reindexes_even_without_changes(tmp_path):
    store = FakeStore("pinecone")
    p = pipeline(tmp_path, [store])
    await p.run()
    assert not (await p.run(force=True)).skipped
    assert store.resets == 2


async def test_changed_content_triggers_a_full_rebuild(tmp_path):
    store = FakeStore("pinecone")
    await pipeline(tmp_path, [store]).run()
    changed = pipeline(tmp_path, [store], texts={"a": "Texto de A, ahora distinto."})
    report = await changed.run()
    assert not report.skipped and set(store.items) == {"a#0"}  # b#0 desaparece: espejo de la fuente


async def test_one_failing_store_does_not_block_the_other(tmp_path):
    down = FakeStore("pinecone", fail=ConnectionError("sin red"))
    up = FakeStore("chroma")
    p = pipeline(tmp_path, [down, up])
    report = await p.run()
    assert report.stores["pinecone"].ok is False
    assert "ConnectionError" in report.stores["pinecone"].error
    assert report.stores["chroma"].ok and set(up.items) == {"a#0", "b#0"}
    assert down.ready_calls == 3  # tres intentos antes de darlo por caído


async def test_transient_store_failure_is_retried_and_recovers(tmp_path):
    flaky = FakeStore("pinecone", fail=ConnectionError("intermitente"), fail_times=2)
    report = await pipeline(tmp_path, [flaky]).run()
    assert report.stores["pinecone"].ok and flaky.ready_calls == 3


async def test_configuration_errors_are_not_retried(tmp_path):
    bad = FakeStore("pinecone", fail=ConfigurationError("dimensión distinta"))
    ok = FakeStore("chroma")
    report = await pipeline(tmp_path, [bad, ok]).run()
    assert bad.ready_calls == 1 and not report.stores["pinecone"].ok


async def test_partial_failure_is_retried_on_the_next_run(tmp_path):
    flaky = FakeStore("pinecone", fail=ConnectionError("caído"))
    ok = FakeStore("chroma")
    p = pipeline(tmp_path, [flaky, ok])
    await p.run()
    flaky.fail = None  # se recupera
    report = await p.run()
    assert (
        not report.skipped and report.stores["pinecone"].ok
    )  # no se da por buena la ingesta parcial


async def test_all_stores_failing_raises_but_keeps_local_chunks_for_lexical_fallback(tmp_path):
    p = pipeline(
        tmp_path,
        [FakeStore("pinecone", fail=ConnectionError("x")), FakeStore("chroma", fail=OSError("y"))],
    )
    with pytest.raises(ProviderUnavailableError, match="pinecone"):
        await p.run()
    assert len(await p.chunk_store.read_chunks()) == 2
    assert (await p.chunk_store.read_manifest()).stores["chroma"].ok is False


async def test_empty_knowledge_base_is_an_error(tmp_path):
    with pytest.raises(IngestError):
        await pipeline(tmp_path, [FakeStore("pinecone")], texts={}).run()


async def test_aclose_closes_every_store(tmp_path):
    a, b = FakeStore("pinecone"), FakeStore("chroma")
    await pipeline(tmp_path, [a, b]).aclose()
    assert a.closed == b.closed == 1


def test_pipeline_requires_a_store(tmp_path):
    with pytest.raises(ValueError):
        pipeline(tmp_path, [])


def test_corpus_version_changes_with_content_metadata_and_model():
    base = [Chunk(id="a#0", text="uno", metadata={"k": "v"})]
    version = corpus_version(base, "m1")
    assert version == corpus_version(list(base), "m1")
    assert version != corpus_version([Chunk(id="a#0", text="dos", metadata={"k": "v"})], "m1")
    assert version != corpus_version([Chunk(id="a#0", text="uno", metadata={"k": "w"})], "m1")
    assert version != corpus_version(base, "m2")
