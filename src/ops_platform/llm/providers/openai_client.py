"""Proveedor OpenAI."""

from __future__ import annotations

from collections.abc import AsyncIterator

import openai

from ops_platform.llm.providers.base import BaseLLMClient
from ops_platform.llm.schemas import GenerationParams


class OpenAIClient(BaseLLMClient):
    name = "openai"
    rate_limit_errors = (openai.RateLimitError,)
    connection_errors = (openai.APIConnectionError,)
    auth_errors = (openai.AuthenticationError, openai.PermissionDeniedError)
    status_errors = (openai.APIStatusError,)

    def build_client(self, api_key: str, timeout: float):
        return openai.AsyncOpenAI(api_key=api_key, timeout=timeout, max_retries=0)

    async def chat(self, params: GenerationParams) -> AsyncIterator[str]:
        # En OpenAI la instrucción de sistema es un mensaje más de la lista.
        messages = []
        if params.system_prompt:
            messages.append({"role": "system", "content": params.system_prompt})
        messages.append({"role": "user", "content": params.prompt})

        optional_args = {}
        if params.temperature is not None:
            optional_args["temperature"] = params.temperature
        if params.top_p is not None:
            optional_args["top_p"] = params.top_p

        response_stream = await self._client.chat.completions.create(
            model=self.model,
            messages=messages,
            max_completion_tokens=params.max_tokens,
            stream=True,
            **optional_args,
        )
        # Cada evento trae un delta de texto; se ignoran los vacíos.
        async for event in response_stream:
            if event.choices and event.choices[0].delta.content:
                yield event.choices[0].delta.content
