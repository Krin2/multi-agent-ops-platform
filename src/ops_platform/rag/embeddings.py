"""Embeddings asíncronos."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import Protocol

import openai

from ops_platform.errors import ProviderUnavailableError
from ops_platform.retry import retry_async
from ops_platform.settings import Settings

TRANSIENT = (openai.RateLimitError, openai.APIConnectionError, openai.InternalServerError)


class Embedder(Protocol):
    model: str

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


class OpenAIEmbedder:
    """Embeddings de OpenAI en lotes. Reintenta los fallos transitorios y, agotados los intentos,
    lanza `ProviderUnavailableError` para que el llamador pueda degradar (p. ej. a BM25)."""

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        timeout: float = 30.0,
        attempts: int = 3,
        batch_size: int = 100,
        base_delay: float = 0.5,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self.model = model
        self.attempts, self.batch_size = attempts, batch_size
        self.base_delay, self._sleep = base_delay, sleep
        # Sin reintentos propios del SDK: los gobierna `retry_async`.
        self._client = openai.AsyncOpenAI(api_key=api_key, timeout=timeout, max_retries=0)

    @classmethod
    def from_settings(cls, settings: Settings) -> OpenAIEmbedder:
        settings.require("openai_api_key", "openai_embedding_model")
        return cls(
            settings.openai_api_key.get_secret_value(),
            settings.openai_embedding_model,
            timeout=settings.llm_timeout_seconds,
            attempts=settings.llm_max_attempts,
        )

    async def _embed(self, batch: list[str]) -> list[list[float]]:
        response = await self._client.embeddings.create(model=self.model, input=batch)
        return [item.embedding for item in sorted(response.data, key=lambda d: d.index)]

    async def _embed_with_retry(self, batch: list[str]) -> list[list[float]]:
        try:
            return await retry_async(
                lambda: self._embed(batch),
                attempts=self.attempts,
                retry_on=TRANSIENT,
                base_delay=self.base_delay,
                sleep=self._sleep,
                label="embeddings",
            )
        except openai.OpenAIError as error:
            raise ProviderUnavailableError(
                f"Embeddings de OpenAI no disponibles: {type(error).__name__}"
            ) from error

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            vectors.extend(
                await self._embed_with_retry(list(texts[start : start + self.batch_size]))
            )
        return vectors

    async def embed_query(self, text: str) -> list[float]:
        return (await self._embed_with_retry([text]))[0]
