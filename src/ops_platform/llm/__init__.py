"""Proveedores de LLM y embeddings (OpenAI, Anthropic).

Clientes asíncronos con streaming, reintentos y respaldo, y cadenas LCEL con salida validada.
"""

from ops_platform.llm.chains import build_chat_models, build_structured_chain
from ops_platform.llm.exceptions import LLMError
from ops_platform.llm.manager import LLMManager
from ops_platform.llm.resilience import with_resilience
from ops_platform.llm.schemas import CallInfo, GenerationParams, GenerationResult

__all__ = [
    "CallInfo",
    "GenerationParams",
    "GenerationResult",
    "LLMError",
    "LLMManager",
    "build_chat_models",
    "build_structured_chain",
    "with_resilience",
]
