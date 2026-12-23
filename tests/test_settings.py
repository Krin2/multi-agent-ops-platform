import pytest
from pydantic import ValidationError

from ops_platform.errors import ConfigurationError
from ops_platform.settings import Settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Aísla las pruebas del entorno y del `.env` real de quien las ejecuta."""
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


def make(**env) -> Settings:
    return Settings(_env_file=None, **env)


def test_defaults_are_safe_without_environment():
    s = make()
    assert s.vector_backend == "pinecone"
    assert s.llm_max_attempts == 3 and s.vector_max_attempts == 3
    assert s.openai_model is None  # los nombres de modelo no tienen valor en el código
    assert not s.fallback_llm_enabled and not s.tracing_enabled


def test_empty_variable_counts_as_unset(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("PHOENIX_COLLECTOR_ENDPOINT", "")
    s = make()
    assert s.openai_api_key is None and not s.tracing_enabled


def test_reads_environment_and_parses_types(monkeypatch):
    monkeypatch.setenv("VECTOR_BACKEND", "chroma")
    monkeypatch.setenv("WORKER_CONCURRENCY", "7")
    monkeypatch.setenv("LLM_FALLBACK_CHAIN", '["anthropic"]')
    s = make()
    assert s.vector_backend == "chroma" and s.worker_concurrency == 7
    assert s.llm_fallback_chain == ["anthropic"]


def test_invalid_vector_backend_is_rejected(monkeypatch):
    monkeypatch.setenv("VECTOR_BACKEND", "weaviate")
    with pytest.raises(ValidationError):
        make()


def test_steps_must_fit_in_recursion_limit(monkeypatch):
    monkeypatch.setenv("MAX_STEPS", "10")
    monkeypatch.setenv("RECURSION_LIMIT", "25")
    with pytest.raises(ValidationError, match="RECURSION_LIMIT de 31"):
        make()


def test_fallback_needs_key_and_model(monkeypatch):
    monkeypatch.setenv("LLM_FALLBACK_CHAIN", '["anthropic"]')
    assert not make().fallback_llm_enabled
    monkeypatch.setenv("ANTHROPIC_API_KEY", "valor-de-prueba")
    assert not make().fallback_llm_enabled
    monkeypatch.setenv("ANTHROPIC_MODEL", "modelo-de-prueba")
    assert make().fallback_llm_enabled


def test_require_names_every_missing_variable():
    with pytest.raises(ConfigurationError) as exc:
        make().require("openai_api_key", "openai_model")
    assert "OPENAI_API_KEY" in str(exc.value) and "OPENAI_MODEL" in str(exc.value)
    assert exc.value.code == "configuration_error"


def test_secrets_never_appear_in_repr(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "valor-secreto-de-prueba")
    s = make()
    assert "valor-secreto-de-prueba" not in repr(s) and "valor-secreto-de-prueba" not in str(s)
    assert s.openai_api_key.get_secret_value() == "valor-secreto-de-prueba"
