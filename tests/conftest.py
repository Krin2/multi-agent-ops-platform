import pytest

from ops_platform.settings import Settings, get_settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Aísla las pruebas del entorno y del `.env` real de quien las ejecuta."""
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    get_settings.cache_clear()


def make_settings(**values) -> Settings:
    """Settings sin leer `.env`, con los valores indicados por nombre de campo."""
    return Settings(_env_file=None, **values)
