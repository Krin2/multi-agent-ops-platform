import pytest

from ops_platform.errors import ProviderUnavailableError
from ops_platform.llm.exceptions import (
    LLMAuthError,
    LLMConnectionError,
    LLMError,
    LLMRateLimitError,
    LLMServerError,
)
from ops_platform.llm.manager import LLMManager
from ops_platform.llm.schemas import CallInfo, GenerationParams

PARAMS = GenerationParams(prompt="hola")


class FakeClient:
    """Proveedor guionado: cada llamada consume una entrada de `script`.

    Una entrada es una lista de fragmentos (str) y excepciones; la excepción se lanza al llegar.
    """

    def __init__(self, name: str, script: list[list]):
        self.name = name
        self.script = list(script)
        self.calls = 0

    async def generate(self, params):
        self.calls += 1
        for item in self.script.pop(0):
            if isinstance(item, Exception):
                raise item
            yield item


def manager(*clients, attempts=3):
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    m = LLMManager(clients, max_attempts=attempts, base_delay=1.0, sleep=fake_sleep)
    m.waits = waits
    return m


async def test_streams_chunks_from_primary():
    primary = FakeClient("openai", [["Hola", " mundo"]])
    result = await manager(primary).complete(PARAMS)
    assert result.text == "Hola mundo"
    assert result.info.provider == "openai" and result.info.attempts == 1
    assert not result.info.fallback_used and result.info.failures == []


async def test_retries_transient_errors_then_succeeds():
    primary = FakeClient(
        "openai", [[LLMRateLimitError("429")], [LLMConnectionError("red")], ["ok"]]
    )
    m = manager(primary)
    result = await m.complete(PARAMS)
    assert result.text == "ok" and result.info.attempts == 3 and primary.calls == 3
    assert not result.info.fallback_used
    assert m.waits == [1.0, 2.0]  # espera creciente entre intentos


async def test_falls_back_to_anthropic_after_three_failed_attempts():
    primary = FakeClient("openai", [[LLMServerError("500")]] * 3)
    backup = FakeClient("anthropic", [["respaldo"]])
    result = await manager(primary, backup).complete(PARAMS)
    assert primary.calls == 3 and backup.calls == 1
    assert result.text == "respaldo"
    assert result.info.provider == "anthropic" and result.info.fallback_used
    assert result.info.attempts == 4 and len(result.info.failures) == 3


async def test_auth_error_is_not_retried_but_uses_fallback():
    primary = FakeClient("openai", [[LLMAuthError("401")]])
    backup = FakeClient("anthropic", [["respaldo"]])
    result = await manager(primary, backup).complete(PARAMS)
    assert primary.calls == 1 and result.info.fallback_used


async def test_non_transient_error_without_fallback_raises_after_one_attempt():
    primary = FakeClient("openai", [[LLMError("400")]])
    with pytest.raises(ProviderUnavailableError):
        await manager(primary).complete(PARAMS)
    assert primary.calls == 1


async def test_failure_after_first_chunk_is_not_retried():
    primary = FakeClient("openai", [["parcial", LLMConnectionError("corte")]])
    backup = FakeClient("anthropic", [["no debe usarse"]])
    received = []
    with pytest.raises(LLMConnectionError):
        async for chunk in manager(primary, backup).stream(PARAMS):
            received.append(chunk)
    assert received == ["parcial"] and primary.calls == 1 and backup.calls == 0


async def test_all_providers_failing_raises_provider_unavailable():
    primary = FakeClient("openai", [[LLMRateLimitError("429")]] * 3)
    backup = FakeClient("anthropic", [[LLMServerError("500")]] * 3)
    with pytest.raises(ProviderUnavailableError) as exc:
        await manager(primary, backup).complete(PARAMS)
    assert exc.value.code == "provider_unavailable"
    assert "openai: LLMRateLimitError: 429" in str(exc.value)  # con el detalle del error
    assert "anthropic: LLMServerError" in str(exc.value)
    assert primary.calls == 3 and backup.calls == 3


async def test_info_can_be_observed_while_streaming():
    info = CallInfo()
    primary = FakeClient("openai", [["a", "b"]])
    chunks = [c async for c in manager(primary).stream(PARAMS, info)]
    assert chunks == ["a", "b"] and info.provider == "openai"


async def test_attempts_are_configurable():
    primary = FakeClient("openai", [[LLMRateLimitError("429")]] * 5)
    with pytest.raises(ProviderUnavailableError):
        await manager(primary, attempts=5).complete(PARAMS)
    assert primary.calls == 5


def test_manager_requires_at_least_one_client():
    with pytest.raises(ValueError):
        LLMManager([])
