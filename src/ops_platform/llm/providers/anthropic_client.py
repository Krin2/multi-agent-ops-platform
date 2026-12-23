"""Proveedor Anthropic."""

from __future__ import annotations

from collections.abc import AsyncIterator

import anthropic

from ops_platform.llm.providers.base import BaseLLMClient
from ops_platform.llm.schemas import GenerationParams


class AnthropicClient(BaseLLMClient):
    name = "anthropic"
    rate_limit_errors = (anthropic.RateLimitError,)
    connection_errors = (anthropic.APIConnectionError,)
    auth_errors = (anthropic.AuthenticationError, anthropic.PermissionDeniedError)
    status_errors = (anthropic.APIStatusError,)

    def build_client(self, api_key: str, timeout: float):
        return anthropic.AsyncAnthropic(api_key=api_key, timeout=timeout, max_retries=0)

    async def chat(self, params: GenerationParams) -> AsyncIterator[str]:
        # En Anthropic la instrucción de sistema es un argumento aparte, no un mensaje.
        optional_args = {}
        if params.system_prompt:
            optional_args["system"] = params.system_prompt

        # Anthropic solo admite temperatura 0-1; temperature/top_p viajan en el body.
        sampling_params = {}
        if params.temperature is not None:
            sampling_params["temperature"] = min(params.temperature, 1.0)
        if params.top_p is not None:
            sampling_params["top_p"] = params.top_p

        # El context manager cierra la conexión aunque se corte el stream.
        async with self._client.messages.stream(
            model=self.model,
            messages=[{"role": "user", "content": params.prompt}],
            max_tokens=params.max_tokens,
            extra_body=sampling_params,
            **optional_args,
        ) as response_stream:
            async for text_chunk in response_stream.text_stream:
                yield text_chunk
