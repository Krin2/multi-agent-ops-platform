"""Coherencia de los archivos de despliegue: un solo comando y nada de secretos en ellos."""

import re
from pathlib import Path

import pytest

from ops_platform.settings import Settings

ROOT = Path(__file__).resolve().parents[1]


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def env_variables(name: str) -> dict[str, str]:
    pairs = re.findall(r"^([A-Z][A-Z0-9_]*)=(.*)$", read(name), re.MULTILINE)
    return dict(pairs)


def test_env_example_declares_every_setting_and_no_secret_values():
    declared = env_variables(".env.example")
    for field in Settings.model_fields:
        assert field.upper() in declared, f"{field.upper()} falta en .env.example"
    secrets = [k for k in declared if re.search(r"(API_KEY|SECRET|TOKEN)$", k)]
    assert secrets and all(declared[k] == "" for k in secrets), "los secretos van vacíos"


def test_no_model_or_index_name_is_hardcoded_in_source():
    """Los nombres de modelo e índice se configuran por entorno, nunca en el código."""
    pattern = re.compile(
        r"gpt-[\w.-]+|text-embedding-[\w-]+|claude-[a-z]+-[\d-]+|bge-reranker[\w-]*"
    )
    offenders = [
        f"{p.relative_to(ROOT)}: {m}"
        for p in (ROOT / "src").rglob("*.py")
        for m in pattern.findall(p.read_text(encoding="utf-8"))
    ]
    assert offenders == []


def test_compose_defines_the_full_stack():
    compose = read("docker-compose.yml")
    for service in ("redis", "chroma", "phoenix", "ingest", "api", "worker"):
        assert re.search(rf"^  {service}:", compose, re.MULTILINE), service
    assert "redis-stack-server" in compose  # el checkpointer exige RediSearch + RedisJSON
    assert "env_file: .env" in compose
    assert "service_completed_successfully" in compose  # el worker espera a la ingesta


def test_compose_pins_image_versions():
    images = re.findall(r"^\s+image:\s*(\S+)", read("docker-compose.yml"), re.MULTILINE)
    assert images, "el compose no declara imágenes"
    for image in images:
        tag = image.partition(":")[2]
        assert tag and tag != "latest", f"{image}: fija una versión para que sea reproducible"


def test_redis_persists_every_write_to_disk():
    compose = read("docker-compose.yml")
    assert "REDIS_ARGS" in compose and "--appendonly yes" in compose


def test_chroma_image_matches_the_pinned_client():
    pyproject = read("pyproject.toml")
    client = re.search(r'"chromadb==([\d.]+)"', pyproject)
    assert client and f"chromadb/chroma:{client.group(1)}" in read("docker-compose.yml")


def test_compose_and_scripts_contain_no_credentials():
    for name in ("docker-compose.yml", "Dockerfile", "run.sh", "run.ps1"):
        text = read(name)
        assert not re.search(r"sk-[A-Za-z0-9]{10,}|pcsk_[A-Za-z0-9]{10,}", text), name


@pytest.mark.parametrize("name", ["run.sh", "run.ps1"])
def test_run_scripts_generate_a_jwt_secret_and_require_provider_keys(name):
    text = read(name)
    assert "JWT_SECRET" in text and "OPENAI_API_KEY" in text and "PINECONE_API_KEY" in text
    assert "docker compose up --build" in text


def test_dockerfile_runs_unprivileged_and_python_312():
    dockerfile = read("Dockerfile")
    assert dockerfile.startswith("FROM python:3.12")
    assert re.search(r"^USER app$", dockerfile, re.MULTILINE)


def test_dockerignore_keeps_secrets_and_local_state_out_of_the_image():
    ignored = read(".dockerignore").splitlines()
    assert {".env", ".git", "data/index"} <= set(ignored)
