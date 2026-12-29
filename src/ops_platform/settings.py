"""Configuración única del sistema, leída de variables de entorno (y de `.env` en local).

Los nombres de modelos, índices y URLs no están escritos en el código: se declaran en `.env`
(plantilla en `.env.example`). Los campos sin valor quedan en `None`, y cada componente exige lo que
necesita con `Settings.require(...)` al arrancar, de modo que el error nombre la variable que falta.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from ops_platform.errors import ConfigurationError

VectorBackend = Literal["pinecone", "chroma", "pinecone-only"]


class Settings(BaseSettings):
    """Parámetros del sistema; cada campo lee la variable de entorno del mismo nombre."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        env_ignore_empty=True,  # `VARIABLE=` en .env equivale a "sin definir"
    )

    # --- LLM principal y de respaldo ---
    openai_api_key: SecretStr | None = None
    openai_model: str | None = None
    openai_embedding_model: str | None = None
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str | None = None
    llm_fallback_chain: list[Literal["anthropic"]] = Field(default_factory=list)
    llm_max_attempts: int = Field(default=3, ge=1, le=10)
    llm_timeout_seconds: float = Field(default=30.0, gt=0)
    # Vacío = temperatura por defecto del modelo. Algunos modelos solo admiten su valor por defecto.
    llm_temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    # Precio en USD por millón de tokens, por nombre de modelo: {"modelo": [entrada, salida]}.
    # Sin precios el sistema informa tokens pero no costo; nunca se estima uno.
    llm_prices: dict[str, tuple[float, float]] = Field(default_factory=dict)

    # --- Base vectorial ---
    vector_backend: VectorBackend = "pinecone"
    vector_max_attempts: int = Field(default=3, ge=1, le=10)
    pinecone_api_key: SecretStr | None = None
    pinecone_index_name: str | None = None
    pinecone_namespace: str | None = None
    pinecone_cloud: str | None = None
    pinecone_region: str | None = None
    chroma_host: str | None = None
    chroma_port: int = Field(default=8000, ge=1, le=65535)
    chroma_collection: str | None = None

    # --- Base de conocimiento ---
    knowledge_dir: Path = Path("data/knowledge")  # documentos fuente (md, pdf, json)
    index_dir: Path = Path("data/index")  # chunks y manifiesto generados por la ingesta
    chunk_size: int = Field(default=600, ge=50)  # tokens
    chunk_overlap: int = Field(default=80, ge=0)
    min_chunk_tokens: int = Field(default=200, ge=0)  # los chunks menores se fusionan con su vecino
    max_chunk_tokens: int = Field(default=800, ge=50)

    # --- Recuperación ---
    retrieval_top_k: int = Field(default=4, ge=1)  # chunks que recibe el agente
    retrieval_candidates: int = Field(default=20, ge=1)  # candidatos por rama antes de fusionar
    hybrid_vector_weight: float = Field(default=1.0, ge=0)
    hybrid_lexical_weight: float = Field(default=1.0, ge=0)
    rerank_enabled: bool = False
    rerank_model: str | None = None
    rerank_candidates: int = Field(default=10, ge=1)  # fusionados que se envían al reranker

    # --- Búsqueda web (opcional) ---
    tavily_api_key: SecretStr | None = None

    # --- Redis, worker y límites de tareas ---
    redis_url: str = "redis://localhost:6379/0"
    job_ttl_seconds: int = Field(default=86400, ge=1)
    checkpoint_ttl_minutes: int = Field(default=1440, ge=1)
    lease_seconds: int = Field(default=30, ge=1)
    worker_concurrency: int = Field(default=5, ge=1)
    job_timeout_seconds: int = Field(default=300, ge=1)

    # --- Orquestador ---
    max_steps: int = Field(default=8, ge=3)
    max_revisions: int = Field(default=2, ge=0)
    recursion_limit: int = Field(default=25, ge=1)

    # --- Observabilidad (endpoint vacío = trazas desactivadas) ---
    phoenix_collector_endpoint: str | None = None
    phoenix_project_name: str = "multi-agent-ops-platform"

    # --- Autenticación ---
    jwt_secret: SecretStr | None = None
    jwt_expire_minutes: int = Field(default=60, ge=1)
    demo_admin_email: str | None = None
    demo_admin_password: SecretStr | None = None
    demo_user_email: str | None = None
    demo_user_password: SecretStr | None = None

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @model_validator(mode="after")
    def _steps_fit_in_recursion_limit(self) -> Self:
        """El tope propio de pasos debe actuar antes que el `GraphRecursionError` de LangGraph."""
        needed = 3 * self.max_steps + 1  # peor caso: supervisor, agente y validación por paso
        if self.recursion_limit < needed:
            raise ValueError(
                f"MAX_STEPS={self.max_steps} necesita RECURSION_LIMIT de {needed} o más."
            )
        return self

    @model_validator(mode="after")
    def _jwt_secret_is_strong(self) -> Self:
        if self.jwt_secret is not None and len(self.jwt_secret.get_secret_value()) < 32:
            raise ValueError("JWT_SECRET debe tener al menos 32 caracteres.")
        return self

    @model_validator(mode="after")
    def _chunking_is_coherent(self) -> Self:
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("CHUNK_OVERLAP debe ser menor que CHUNK_SIZE.")
        if self.max_chunk_tokens < self.chunk_size:
            raise ValueError("MAX_CHUNK_TOKENS no puede ser menor que CHUNK_SIZE.")
        return self

    @property
    def fallback_llm_enabled(self) -> bool:
        """El respaldo se activa solo si está en la cadena y tiene clave y modelo."""
        return (
            "anthropic" in self.llm_fallback_chain
            and self.anthropic_api_key is not None
            and self.anthropic_model is not None
        )

    @property
    def tracing_enabled(self) -> bool:
        return bool(self.phoenix_collector_endpoint)

    def require(self, *fields: str) -> None:
        """Falla con la lista de variables de entorno que faltan entre las indicadas."""
        missing = [name.upper() for name in fields if getattr(self, name) is None]
        if missing:
            raise ConfigurationError(
                "Faltan variables de entorno: " + ", ".join(missing) + ". Ver .env.example."
            )


@lru_cache
def get_settings() -> Settings:
    """Configuración compartida del proceso. En pruebas, `get_settings.cache_clear()`."""
    return Settings()
