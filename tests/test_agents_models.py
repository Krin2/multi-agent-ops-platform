"""Reintentos y respaldo de los modelos de los agentes (nodos con y sin herramientas)."""

import httpx
import openai
import pytest
from langchain_core.language_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage

from fakes import report, scripted
from ops_platform.agents.analyst_agent import make_analyst_node
from ops_platform.agents.models import AgentModels
from ops_platform.agents.state import initial_state

REQUEST = httpx.Request("POST", "https://x.test")


def rate_limit() -> openai.RateLimitError:
    return openai.RateLimitError("429", response=httpx.Response(429, request=REQUEST), body=None)


class Flaky(GenericFakeChatModel):
    """Falla las primeras `failures` veces con `error` y luego responde el guion."""

    failures: int = 0
    error: Exception | None = None
    attempts: int = 0

    def _generate(self, messages, *args, **kwargs):
        self.attempts += 1
        if self.attempts <= self.failures:
            raise self.error
        return super()._generate(messages, *args, **kwargs)

    def bind_tools(self, tools, **kwargs):
        return self


def flaky(*messages, failures=0, error=None) -> Flaky:
    return Flaky(messages=iter(messages), failures=failures, error=error)


async def test_text_node_retries_transient_errors_three_times():
    primary = flaky(AIMessage("listo"), failures=2, error=rate_limit())
    reply = await AgentModels(primary, retry_delay=0).text().ainvoke([HumanMessage("hola")])
    assert reply.text == "listo" and primary.attempts == 3


async def test_text_node_falls_back_after_three_failed_attempts():
    primary = flaky(failures=99, error=rate_limit())
    backup = flaky(AIMessage("desde Anthropic"))
    reply = await AgentModels(primary, backup, retry_delay=0).text().ainvoke([HumanMessage("hola")])
    assert reply.text == "desde Anthropic"
    assert primary.attempts == 3 and backup.attempts == 1


async def test_authentication_errors_skip_retries_and_use_the_fallback():
    primary = flaky(
        failures=99,
        error=openai.AuthenticationError(
            "401", response=httpx.Response(401, request=REQUEST), body=None
        ),
    )
    backup = flaky(AIMessage("respaldo"))
    reply = await AgentModels(primary, backup, retry_delay=0).text().ainvoke([HumanMessage("x")])
    assert reply.text == "respaldo" and primary.attempts == 1


async def test_without_fallback_the_error_surfaces():
    primary = flaky(failures=99, error=rate_limit())
    with pytest.raises(openai.RateLimitError):
        await AgentModels(primary, retry_delay=0).text().ainvoke([HumanMessage("x")])
    assert primary.attempts == 3


async def test_agent_with_tools_retries_then_falls_back():
    """El especialista (create_agent) usa el mismo contrato: 3 intentos y luego el respaldo."""
    primary = flaky(failures=99, error=rate_limit())
    backup = scripted(report("Creció 18 %", []))
    models = AgentModels(primary, backup, retry_delay=0)
    state = {**initial_state("¿Cómo van las ventas?"), "instruction": "analiza", "step_count": 1}
    result = await make_analyst_node(models)(state)
    assert primary.attempts == 3
    assert result["contributions"][0]["output"].startswith("Creció 18 %")


def test_middleware_order_is_fallback_outside_retry():
    names = [type(m).__name__ for m in AgentModels(scripted(), scripted()).middleware()]
    assert names == ["ModelFallbackMiddleware", "ModelRetryMiddleware"]
    assert [type(m).__name__ for m in AgentModels(scripted()).middleware()] == [
        "ModelRetryMiddleware"
    ]
