"""Reintentos asíncronos con espera creciente, compartidos por las capas que llaman a servicios."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

logger = logging.getLogger(__name__)


async def retry_async[T](
    operation: Callable[[], Awaitable[T]],
    *,
    attempts: int,
    retry_on: tuple[type[Exception], ...],
    fatal: tuple[type[Exception], ...] = (),
    base_delay: float = 0.5,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    label: str = "operación",
) -> T:
    """Ejecuta `operation` hasta `attempts` veces.

    Solo reintenta las excepciones de `retry_on`, salvo las de `fatal` (que se propagan de
    inmediato aunque encajen en `retry_on`); cualquier otra también se propaga. Agotados los
    intentos, relanza la última excepción. La espera se duplica en cada intento.
    """
    if attempts < 1:
        raise ValueError("attempts debe ser al menos 1")
    for attempt in range(1, attempts + 1):
        try:
            return await operation()
        except fatal:
            raise
        except retry_on as error:
            if attempt == attempts:
                raise
            logger.warning(
                "Reintento de %s", label, extra={"attempt": attempt, "error": type(error).__name__}
            )
            await sleep(base_delay * 2 ** (attempt - 1))
    raise AssertionError("inalcanzable")  # pragma: no cover
