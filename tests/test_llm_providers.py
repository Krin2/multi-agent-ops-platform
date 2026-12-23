from types import SimpleNamespace

import anthropic
import httpx
import openai
import pytest
from tests.conftest import make_settings

from ops_platform.errors import ConfigurationError
from ops_platform.llm.exceptions import (
    LLMAuthError,
    LLMConnectionError,
    LLMError,
    LLMRateLimitError,
    LLMServerError,
    LLMValidationError,
)
from ops_platform.llm.manager import LLMManager
from ops_platform.llm.providers import AnthropicClient, OpenAIClient
from ops_platform.llm.schemas import GenerationParams

REQUEST = httpx.Request("POST", "https://api.invalid/v1")


def sdk_error(sdk, name: str, status: int):
    response = httpx.Response(status, request=REQUEST)
    return getattr(sdk, name)("fallo", response=response, body=None)


def raising(error: Exception):
    async def chat(self, params):
        raise error
        yield  # pragma: no cover  (hace de esto un async generator)

    return chat


CASES = [
    (OpenAIClient, openai, "RateLimitError", 429, LLMRateLimitError),
    (OpenAIClient, openai, "AuthenticationError", 401, LLMAuthError),
    (OpenAIClient, openai, "InternalServerError", 500, LLMServerError),
    (OpenAIClient, openai, "BadRequestError", 400, LLMError),
    (AnthropicClient, anthropic, "RateLimitError", 429, LLMRateLimitError),
    (AnthropicClient, anthropic, "AuthenticationError", 401, LLMAuthError),
    (AnthropicClient, anthropic, "InternalServerError", 500, LLMServerError),
    (AnthropicClient, anthropic, "BadRequestError", 400, LLMError),
]


@pytest.mark.parametrize(("client_cls", "sdk", "name", "status", "expected"), CASES)
async def test_sdk_errors_are_translated(monkeypatch, client_cls, sdk, name, status, expected):
    client = client_cls("clave-de-prueba", "modelo-de-prueba")
    monkeypatch.setattr(client_cls, "chat", raising(sdk_error(sdk, name, status)))
    with pytest.raises(expected) as exc:
        [c async for c in client.generate(GenerationParams(prompt="hola"))]
    assert type(exc.value) is expected  # no una subclase más genérica ni más específica


@pytest.mark.parametrize("client_cls", [OpenAIClient, AnthropicClient])
async def test_connection_errors_are_translated(monkeypatch, client_cls):
    sdk = openai if client_cls is OpenAIClient else anthropic
    client = client_cls("clave-de-prueba", "modelo-de-prueba")
    monkeypatch.setattr(client_cls, "chat", raising(sdk.APIConnectionError(request=REQUEST)))
    with pytest.raises(LLMConnectionError):
        [c async for c in client.generate(GenerationParams(prompt="hola"))]


@pytest.mark.parametrize("client_cls", [OpenAIClient, AnthropicClient])
def test_sdk_clients_have_no_hidden_retries(client_cls):
    """Los reintentos son del manager: el SDK no debe sumar los suyos."""
    client = client_cls("clave-de-prueba", "modelo-de-prueba", timeout=12.0)
    assert client._client.max_retries == 0
    assert client._client.timeout == 12.0


async def test_openai_sends_system_prompt_and_sampling_params():
    client = OpenAIClient("clave-de-prueba", "modelo-de-prueba")
    seen = {}

    async def events():
        for text in ["Ho", None, "la"]:
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text))])
        yield SimpleNamespace(choices=[])

    async def create(**kwargs):
        seen.update(kwargs)
        return events()

    client._client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    params = GenerationParams(prompt="hola", system_prompt="sé breve", top_p=0.5, max_tokens=50)
    assert "".join([c async for c in client.generate(params)]) == "Hola"
    assert seen["model"] == "modelo-de-prueba" and seen["stream"] is True
    assert seen["messages"][0] == {"role": "system", "content": "sé breve"}
    assert seen["max_completion_tokens"] == 50 and seen["top_p"] == 0.5
    assert "temperature" not in seen  # sin indicarla rige la del modelo: algunos no admiten otra


async def test_openai_sends_temperature_only_when_requested():
    client = OpenAIClient("clave-de-prueba", "modelo-de-prueba")
    seen = {}

    async def events():
        yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="ok"))])

    async def create(**kwargs):
        seen.update(kwargs)
        return events()

    client._client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    [c async for c in client.generate(GenerationParams(prompt="hola", temperature=0.3))]
    assert seen["temperature"] == 0.3


async def test_anthropic_caps_temperature_and_passes_system_apart():
    client = AnthropicClient("clave-de-prueba", "modelo-de-prueba")
    seen = {}

    class Stream:
        async def __aenter__(self):
            async def text():
                for t in ["Ho", "la"]:
                    yield t

            return SimpleNamespace(text_stream=text())

        async def __aexit__(self, *exc):
            return False

    def stream(**kwargs):
        seen.update(kwargs)
        return Stream()

    client._client = SimpleNamespace(messages=SimpleNamespace(stream=stream))
    params = GenerationParams(prompt="hola", system_prompt="sé breve", temperature=1.8)
    assert "".join([c async for c in client.generate(params)]) == "Hola"
    assert seen["system"] == "sé breve"
    assert seen["extra_body"]["temperature"] == 1.0  # Anthropic admite hasta 1


async def test_anthropic_omits_temperature_by_default():
    client = AnthropicClient("clave-de-prueba", "modelo-de-prueba")
    seen = {}

    class Stream:
        async def __aenter__(self):
            async def text():
                yield "ok"

            return SimpleNamespace(text_stream=text())

        async def __aexit__(self, *exc):
            return False

    def stream(**kwargs):
        seen.update(kwargs)
        return Stream()

    client._client = SimpleNamespace(messages=SimpleNamespace(stream=stream))
    [c async for c in client.generate(GenerationParams(prompt="hola"))]
    assert "temperature" not in seen["extra_body"]
    assert seen["messages"] == [{"role": "user", "content": "hola"}]


def test_params_validation_reports_each_problem():
    with pytest.raises(LLMValidationError) as exc:
        GenerationParams.validated(prompt="  ", temperature=5, max_tokens=0)
    assert len(exc.value.messages) == 3
    assert exc.value.code == "invalid_request"


def test_from_settings_builds_primary_only_by_default():
    settings = make_settings(openai_api_key="clave-de-prueba", openai_model="modelo-de-prueba")
    manager = LLMManager.from_settings(settings)
    assert [c.name for c in manager.clients] == ["openai"]
    assert manager.max_attempts == 3


def test_from_settings_adds_anthropic_when_configured():
    settings = make_settings(
        openai_api_key="clave-de-prueba",
        openai_model="modelo-de-prueba",
        anthropic_api_key="otra-clave-de-prueba",
        anthropic_model="otro-modelo",
        llm_fallback_chain=["anthropic"],
        llm_max_attempts=4,
    )
    manager = LLMManager.from_settings(settings)
    assert [c.name for c in manager.clients] == ["openai", "anthropic"]
    assert manager.max_attempts == 4


def test_from_settings_without_openai_key_names_the_variable():
    with pytest.raises(ConfigurationError, match="OPENAI_API_KEY"):
        LLMManager.from_settings(make_settings())
