"""Trazas con Arize Phoenix (OpenTelemetry + OpenInference).

- `init_tracing` registra el exportador OTLP hacia Phoenix e instrumenta LangChain/LangGraph:
  cada nodo, llamada al LLM y herramienta (incluido `search_knowledge`) queda como un span.
- `trace_job` abre un span raíz por job con atributos de negocio: id del job, id y rol de quien lo
  pidió (nunca el correo), tipo de ejecución y estado final. Los spans del grafo cuelgan de él.

Sin `PHOENIX_COLLECTOR_ENDPOINT` las trazas están desactivadas y `trace_job` no hace nada.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.trace import Span, Status, StatusCode

from ops_platform.settings import Settings

logger = logging.getLogger(__name__)

TRACER_NAME = "ops_platform"
_provider = None


def init_tracing(settings: Settings, *, provider=None) -> bool:
    """Activa las trazas. `provider` permite inyectar uno propio (pruebas)."""
    global _provider
    if provider is None:
        if not settings.tracing_enabled:
            return False
        from phoenix.otel import register

        provider = register(
            project_name=settings.phoenix_project_name,
            endpoint=settings.phoenix_collector_endpoint,
            batch=True,
            auto_instrument=False,
        )
    from openinference.instrumentation.langchain import LangChainInstrumentor

    LangChainInstrumentor().instrument(tracer_provider=provider, skip_dep_check=True)
    _provider = provider
    logger.info("Trazas activadas", extra={"project": settings.phoenix_project_name})
    return True


@contextmanager
def trace_job(
    job_id: str,
    query: str,
    kind: str,
    *,
    user_id: str | None = None,
    user_role: str | None = None,
) -> Iterator[Span]:
    tracer = (_provider or trace.get_tracer_provider()).get_tracer(TRACER_NAME)
    attributes = {
        "openinference.span.kind": "CHAIN",
        "input.value": query,
        "job.id": job_id,
        "job.kind": kind,
        "session.id": job_id,
    }
    if user_id:
        attributes["user.id"] = user_id
    if user_role:
        attributes["user.role"] = user_role
    with tracer.start_as_current_span("job", attributes=attributes) as span:
        try:
            yield span
        except BaseException as error:
            span.set_status(Status(StatusCode.ERROR, type(error).__name__))
            raise


def record_result(span: Span, status: str, output: str = "", **attributes: str | bool) -> None:
    """Estado final del job y su salida en el span raíz."""
    span.set_attribute("job.status", status)
    if output:
        span.set_attribute("output.value", output)
    for key, value in attributes.items():
        span.set_attribute(key, value)


def flush() -> None:
    if _provider is not None and hasattr(_provider, "force_flush"):
        _provider.force_flush()
