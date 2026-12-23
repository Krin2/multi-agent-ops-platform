import pytest

from ops_platform.errors import ConfigurationError, ProviderUnavailableError
from ops_platform.rag.models import ScoredChunk
from ops_platform.rag.resilience import ResilientVectorSearch


def hit(id: str, backend: str) -> ScoredChunk:
    return ScoredChunk(id=id, text="t", score=1.0, backend=backend)


class FakeEmbedder:
    model = "m"

    def __init__(self, fail: Exception | None = None):
        self.fail, self.calls = fail, 0

    async def embed_query(self, text):
        self.calls += 1
        if self.fail:
            raise self.fail
        return [0.1, 0.2, 0.3]


class FakeStore:
    def __init__(self, name: str, failures: list[Exception] | None = None):
        self.name = name
        self.failures = list(failures or [])
        self.ready_calls = self.queries = self.closed = 0

    async def ensure_ready(self, dimension):
        self.ready_calls += 1

    async def query(self, vector, top_k, where=None):
        self.queries += 1
        if self.failures:
            raise self.failures.pop(0)
        return [hit(f"{self.name}#0", self.name)]

    async def aclose(self):
        self.closed += 1


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


async def no_sleep(_):
    return None


def search(*stores, embedder=None, clock=None, **kw) -> ResilientVectorSearch:
    return ResilientVectorSearch(
        embedder or FakeEmbedder(), stores, sleep=no_sleep, clock=clock or Clock(), **kw
    )


async def test_primary_answers_without_degradation():
    primary, backup = FakeStore("pinecone"), FakeStore("chroma")
    result = await search(primary, backup).search("q", 3)
    assert result.backend == "pinecone" and not result.degraded and backup.queries == 0


async def test_transient_failure_is_retried_on_the_primary():
    primary = FakeStore("pinecone", [ConnectionError("x"), ConnectionError("y")])
    result = await search(primary, FakeStore("chroma")).search("q", 3)
    assert result.backend == "pinecone" and primary.queries == 3 and not result.degraded


async def test_falls_back_to_chroma_after_three_failed_attempts():
    primary = FakeStore("pinecone", [ConnectionError("x")] * 3)
    backup = FakeStore("chroma")
    result = await search(primary, backup).search("q", 3)
    assert primary.queries == 3 and backup.queries == 1
    assert result.backend == "chroma" and result.degraded
    assert result.notes == ["pinecone: ConnectionError"]


async def test_failed_store_is_skipped_during_the_cooldown_then_retried():
    clock = Clock()
    primary = FakeStore("pinecone", [ConnectionError("x")] * 3)
    backup = FakeStore("chroma")
    s = search(primary, backup, clock=clock, cooldown=30.0)
    await s.search("q", 3)
    second = await s.search("q", 3)
    assert primary.queries == 3 and second.backend == "chroma"  # sin reintentos mientras está caído
    assert "omitido" in second.notes[0]
    clock.now += 31  # pasado el enfriamiento, vuelve a intentarlo
    third = await s.search("q", 3)
    assert primary.queries == 4 and third.backend == "pinecone" and not third.degraded


async def test_recovered_store_is_prepared_again():
    clock = Clock()
    primary = FakeStore("pinecone", [ConnectionError("x")] * 3)
    s = search(primary, FakeStore("chroma"), clock=clock)
    await s.search("q", 3)
    clock.now += 31
    await s.search("q", 3)
    assert primary.ready_calls == 2  # cae: se descarta su estado; vuelve: se prepara otra vez


async def test_configuration_errors_are_not_retried():
    primary = FakeStore("pinecone", [ConfigurationError("dimensión")])
    result = await search(primary, FakeStore("chroma")).search("q", 3)
    assert primary.queries == 1 and result.backend == "chroma"


async def test_all_stores_down_raises_provider_unavailable():
    a = FakeStore("pinecone", [OSError("x")] * 3)
    b = FakeStore("chroma", [OSError("y")] * 3)
    with pytest.raises(ProviderUnavailableError, match="pinecone.*chroma"):
        await search(a, b).search("q", 3)


async def test_embedding_failure_is_propagated_without_touching_the_stores():
    primary = FakeStore("pinecone")
    s = search(primary, embedder=FakeEmbedder(ProviderUnavailableError("embeddings")))
    with pytest.raises(ProviderUnavailableError, match="embeddings"):
        await s.search("q", 3)
    assert primary.queries == 0


async def test_aclose_closes_all_stores():
    a, b = FakeStore("pinecone"), FakeStore("chroma")
    await search(a, b).aclose()
    assert a.closed == b.closed == 1


def test_requires_at_least_one_store():
    with pytest.raises(ValueError):
        ResilientVectorSearch(FakeEmbedder(), [])
