import httpx
import openai
import pytest
from langchain_anthropic import ChatAnthropic
from langchain_core.exceptions import OutputParserException
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field
from tests.conftest import make_settings

from ops_platform.llm.chains import build_chat_models, build_structured_chain
from ops_platform.llm.resilience import with_resilience

REQUEST = httpx.Request("POST", "https://api.invalid/v1")


def flaky(name: str, failures: list[Exception], result: str = "ok"):
    """Runnable que falla según `failures` (una excepción por llamada) y luego responde."""
    pending = list(failures)
    calls = {"n": 0}

    async def run(_):
        calls["n"] += 1
        if pending:
            raise pending.pop(0)
        return f"{name}:{result}"

    runnable = RunnableLambda(run, name=name)
    runnable.calls = calls
    return runnable


def bad_output():
    return OutputParserException("JSON inválido")


async def test_retries_invalid_output_then_succeeds():
    primary = flaky("openai", [bad_output(), bad_output()])
    chain = with_resilience(primary, attempts=3, jitter=False)
    assert await chain.ainvoke("x") == "openai:ok"
    assert primary.calls["n"] == 3


async def test_falls_back_after_exhausting_attempts():
    primary = flaky("openai", [bad_output()] * 3)
    backup = flaky("anthropic", [])
    chain = with_resilience(primary, backup, attempts=3, jitter=False)
    assert await chain.ainvoke("x") == "anthropic:ok"
    assert primary.calls["n"] == 3 and backup.calls["n"] == 1


async def test_fallback_is_also_retried():
    primary = flaky("openai", [bad_output()] * 3)
    backup = flaky("anthropic", [bad_output()])
    chain = with_resilience(primary, backup, attempts=3, jitter=False)
    assert await chain.ainvoke("x") == "anthropic:ok"
    assert backup.calls["n"] == 2


async def test_raises_when_primary_and_fallback_are_exhausted():
    primary = flaky("openai", [bad_output()] * 3)
    backup = flaky("anthropic", [bad_output()] * 3)
    with pytest.raises(OutputParserException):
        await with_resilience(primary, backup, attempts=3, jitter=False).ainvoke("x")


async def test_no_fallback_configured_raises_after_attempts():
    primary = flaky("openai", [bad_output()] * 5)
    with pytest.raises(OutputParserException):
        await with_resilience(primary, attempts=3, jitter=False).ainvoke("x")
    assert primary.calls["n"] == 3


async def test_auth_error_skips_retries_but_uses_fallback():
    auth = openai.AuthenticationError(
        "clave rechazada", response=httpx.Response(401, request=REQUEST), body=None
    )
    primary = flaky("openai", [auth])
    backup = flaky("anthropic", [])
    chain = with_resilience(primary, backup, attempts=3, jitter=False)
    assert await chain.ainvoke("x") == "anthropic:ok"
    assert primary.calls["n"] == 1


async def test_programming_errors_are_not_masked_by_the_fallback():
    primary = flaky("openai", [KeyError("bug")])
    backup = flaky("anthropic", [])
    with pytest.raises(KeyError):
        await with_resilience(primary, backup, attempts=3, jitter=False).ainvoke("x")
    assert backup.calls["n"] == 0


class Verdict(BaseModel):
    level: str = Field(pattern="^(baja|media|alta)$")
    summary: str = Field(min_length=1)


class FakeChatModel:
    """Imita `with_structured_output`: devuelve respuestas guionadas validadas contra el esquema."""

    def __init__(self, replies: list[dict]):
        self.replies = list(replies)
        self.calls = 0

    def with_structured_output(self, schema):
        async def run(_):
            self.calls += 1
            return schema.model_validate(self.replies.pop(0))

        return RunnableLambda(run)


PROMPT = ChatPromptTemplate.from_messages([("human", "Analiza: {text}")])


async def test_structured_chain_retries_when_output_breaks_the_schema():
    primary = FakeChatModel(
        [{"level": "urgente", "summary": "x"}, {"level": "alta", "summary": "ok"}]
    )
    chain = build_structured_chain(
        Verdict, PROMPT, make_settings(), models=(primary, None), jitter=False
    )
    result = await chain.ainvoke({"text": "caída de Redis"})
    assert isinstance(result, Verdict) and result.level == "alta"
    assert primary.calls == 2


async def test_structured_chain_uses_fallback_after_three_invalid_outputs():
    bad = {"level": "urgente", "summary": "x"}
    primary = FakeChatModel([bad] * 3)
    backup = FakeChatModel([{"level": "media", "summary": "respaldo"}])
    chain = build_structured_chain(
        Verdict, PROMPT, make_settings(), models=(primary, backup), jitter=False
    )
    result = await chain.ainvoke({"text": "x"})
    assert result.summary == "respaldo" and primary.calls == 3 and backup.calls == 1


def test_build_chat_models_primary_only_without_fallback_config():
    settings = make_settings(openai_api_key="clave-de-prueba", openai_model="modelo-de-prueba")
    primary, fallback = build_chat_models(settings)
    assert isinstance(primary, ChatOpenAI) and fallback is None
    assert primary.max_retries == 0  # los reintentos los gobierna with_resilience
    assert primary.temperature is None  # rige la del modelo (algunos no admiten otra)


def test_build_chat_models_uses_the_configured_temperature():
    settings = make_settings(
        openai_api_key="clave-de-prueba", openai_model="modelo-de-prueba", llm_temperature=0.2
    )
    primary, _ = build_chat_models(settings)
    assert primary.temperature == 0.2


def test_build_chat_models_adds_anthropic_when_enabled():
    settings = make_settings(
        openai_api_key="clave-de-prueba",
        openai_model="modelo-de-prueba",
        anthropic_api_key="otra-clave-de-prueba",
        anthropic_model="otro-modelo",
        llm_fallback_chain=["anthropic"],
    )
    primary, fallback = build_chat_models(settings)
    assert isinstance(fallback, ChatAnthropic) and fallback.max_retries == 0
