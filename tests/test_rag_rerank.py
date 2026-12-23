from types import SimpleNamespace

import pytest
from tests.conftest import make_settings

import ops_platform.rag.rerank as rerank_module
from ops_platform.rag.models import ScoredChunk
from ops_platform.rag.rerank import PineconeReranker, RerankUnavailableError, is_quota_error


class FakeApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class FakeInference:
    def __init__(self, failures: list[Exception] | None = None):
        self.failures, self.calls = list(failures or []), []

    async def rerank(self, **kwargs):
        self.calls.append(kwargs)
        if self.failures:
            raise self.failures.pop(0)
        scores = [0.1, 0.9, 0.5]
        return SimpleNamespace(
            data=[
                SimpleNamespace(index=i, score=s)
                for i, s in enumerate(scores[: len(kwargs["documents"])])
            ]
        )


class FakePinecone:
    inference = FakeInference()
    closed = False

    def __init__(self, api_key):
        pass

    async def close(self):
        type(self).closed = True


@pytest.fixture
def fake(monkeypatch):
    FakePinecone.inference, FakePinecone.closed = FakeInference(), False
    monkeypatch.setattr(rerank_module, "PineconeAsyncio", FakePinecone)
    return FakePinecone


async def no_sleep(_: float) -> None:
    return None


def chunks() -> list[ScoredChunk]:
    return [ScoredChunk(id=f"c{i}", text=f"texto {i}", score=0.0) for i in range(3)]


def reranker(**kw) -> PineconeReranker:
    return PineconeReranker("clave-de-prueba", "modelo-de-prueba", sleep=no_sleep, **kw)


async def test_orders_by_score_and_replaces_the_score(fake):
    result = await reranker().rerank("consulta", chunks(), top_n=2)
    assert [c.id for c in result] == ["c1", "c2"]
    assert [c.score for c in result] == [0.9, 0.5] and result[0].backend == "rerank"
    sent = fake.inference.calls[0]
    assert sent["model"] == "modelo-de-prueba" and sent["query"] == "consulta"
    assert sent["documents"][0] == {"id": "c0", "text": "texto 0"} and sent["top_n"] == 2


async def test_empty_input_makes_no_request(fake):
    r = reranker()
    assert await r.rerank("q", [], 3) == [] and r.requests == 0


async def test_transient_failures_are_retried(fake):
    fake.inference = FakeInference(
        [FakeApiError(503, "no disponible"), FakeApiError(503, "otra vez")]
    )
    r = reranker()
    assert len(await r.rerank("q", chunks(), 3)) == 3 and r.requests == 3


async def test_exhausted_attempts_raise_rerank_unavailable(fake):
    fake.inference = FakeInference([FakeApiError(503, "x")] * 3)
    with pytest.raises(RerankUnavailableError, match="FakeApiError"):
        await reranker().rerank("q", chunks(), 3)


async def test_quota_exhaustion_is_reported_as_such(fake):
    fake.inference = FakeInference(
        [FakeApiError(429, "You have reached the limit for the current month")] * 3
    )
    with pytest.raises(RerankUnavailableError, match="cuota agotada"):
        await reranker().rerank("q", chunks(), 3)


async def test_request_cap_protects_the_quota(fake):
    r = reranker(max_requests=1)
    await r.rerank("q", chunks(), 3)
    with pytest.raises(RerankUnavailableError, match="Tope"):
        await r.rerank("q", chunks(), 3)


async def test_aclose_closes_the_client(fake):
    r = reranker()
    await r.rerank("q", chunks(), 3)
    await r.aclose()
    assert fake.closed


def test_quota_detection():
    assert is_quota_error(FakeApiError(429, "limit for the current month"))
    assert not is_quota_error(FakeApiError(429, "demasiadas solicitudes por minuto"))
    assert not is_quota_error(FakeApiError(500, "month"))


def test_from_settings_requires_the_model_name():
    from ops_platform.errors import ConfigurationError

    with pytest.raises(ConfigurationError, match="RERANK_MODEL"):
        PineconeReranker.from_settings(make_settings(pinecone_api_key="clave-de-prueba"))
