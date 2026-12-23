from types import SimpleNamespace

import httpx
import openai
import pytest
from tests.conftest import make_settings

from ops_platform.errors import ProviderUnavailableError
from ops_platform.rag.embeddings import OpenAIEmbedder

REQUEST = httpx.Request("POST", "https://api.invalid/v1/embeddings")


def sdk_error(name: str, status: int):
    return getattr(openai, name)(
        "fallo", response=httpx.Response(status, request=REQUEST), body=None
    )


class FakeEmbeddings:
    def __init__(self, failures: list[Exception] | None = None):
        self.failures = list(failures or [])
        self.batches: list[list[str]] = []

    async def create(self, *, model: str, input: list[str]):
        self.batches.append(input)
        if self.failures:
            raise self.failures.pop(0)
        # El orden de respuesta puede no coincidir con el de entrada: el cliente debe reordenar.
        data = [
            SimpleNamespace(index=i, embedding=[float(len(t)), 0.0]) for i, t in enumerate(input)
        ]
        return SimpleNamespace(data=list(reversed(data)))


async def no_sleep(_: float) -> None:
    return None


def embedder(fake: FakeEmbeddings, **kwargs) -> OpenAIEmbedder:
    e = OpenAIEmbedder("clave-de-prueba", "modelo-de-prueba", sleep=no_sleep, **kwargs)
    e._client = SimpleNamespace(embeddings=fake)
    return e


async def test_documents_are_embedded_in_batches_and_keep_their_order():
    fake = FakeEmbeddings()
    vectors = await embedder(fake, batch_size=2).embed_documents(["a", "bb", "ccc", "dddd", "e"])
    assert [len(b) for b in fake.batches] == [2, 2, 1]
    assert [v[0] for v in vectors] == [1.0, 2.0, 3.0, 4.0, 1.0]


async def test_query_returns_a_single_vector():
    assert await embedder(FakeEmbeddings()).embed_query("hola") == [4.0, 0.0]


async def test_transient_errors_are_retried():
    fake = FakeEmbeddings([sdk_error("RateLimitError", 429), sdk_error("InternalServerError", 500)])
    assert await embedder(fake).embed_query("x") == [1.0, 0.0]
    assert len(fake.batches) == 3


async def test_exhausted_attempts_raise_provider_unavailable():
    fake = FakeEmbeddings([sdk_error("RateLimitError", 429)] * 3)
    with pytest.raises(ProviderUnavailableError, match="RateLimitError"):
        await embedder(fake, attempts=3).embed_query("x")
    assert len(fake.batches) == 3


async def test_auth_errors_are_not_retried():
    fake = FakeEmbeddings([sdk_error("AuthenticationError", 401)])
    with pytest.raises(ProviderUnavailableError):
        await embedder(fake).embed_query("x")
    assert len(fake.batches) == 1


def test_sdk_client_has_no_hidden_retries():
    e = OpenAIEmbedder("clave-de-prueba", "modelo-de-prueba", timeout=9.0)
    assert e._client.max_retries == 0 and e._client.timeout == 9.0


def test_from_settings_uses_configured_model_and_attempts():
    settings = make_settings(
        openai_api_key="clave-de-prueba",
        openai_embedding_model="modelo-de-embeddings",
        llm_max_attempts=5,
    )
    e = OpenAIEmbedder.from_settings(settings)
    assert e.model == "modelo-de-embeddings" and e.attempts == 5
