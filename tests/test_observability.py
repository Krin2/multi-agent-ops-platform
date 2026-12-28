"""Trazas: span raíz por job con atributos de negocio y spans del grafo colgando de él."""

import asyncio

import fakeredis
import pytest
from openinference.instrumentation.langchain import LangChainInstrumentor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

import scenarios
from conftest import make_settings
from fakes import FakeRetriever
from ops_platform.graph import AgentModels, build_graph
from ops_platform.infra import JobStore, QueueMessage, Status
from ops_platform.observability import init_tracing, record_result, trace_job
from ops_platform.worker.runner import run_job

SETTINGS = make_settings()


@pytest.fixture
def spans():
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    assert init_tracing(SETTINGS, provider=provider)
    yield exporter
    LangChainInstrumentor().uninstrument()


def test_tracing_is_off_without_an_endpoint():
    assert init_tracing(make_settings()) is False
    with trace_job("j", "consulta", "run") as span:  # no falla ni exige configuración
        record_result(span, "DONE", "ok")


async def test_a_job_produces_one_root_span_with_the_graph_below_it(spans):
    store = JobStore(fakeredis.FakeAsyncRedis(decode_responses=True))
    await store.create("job-1", scenarios.QUERY, owner_id="user-123", owner_role="user")
    graph = build_graph(
        AgentModels(scenarios.happy_path(), retry_delay=0), FakeRetriever(), SETTINGS
    )
    await run_job(QueueMessage(job_id="job-1"), graph, store, SETTINGS)
    assert (await store.get("job-1")).status == Status.DONE

    finished = spans.get_finished_spans()
    (root,) = [s for s in finished if s.name == "job"]
    attrs = root.attributes
    assert attrs["job.id"] == "job-1" and attrs["user.id"] == "user-123"
    assert attrs["user.role"] == "user" and attrs["job.status"] == "DONE"
    assert "VEN-AROMA" in attrs["output.value"]
    # La traza completa comparte un único trace_id y todo cuelga del span raíz.
    assert {s.context.trace_id for s in finished} == {root.context.trace_id}
    names = {s.name for s in finished}
    assert {"supervisor", "research", "analyst", "synthesizer", "validator"} <= names
    assert "search_knowledge" in names  # la herramienta RAG aparece como span


async def test_failed_job_marks_the_root_span_as_error(spans):
    class Boom:
        async def ainvoke(self, *_):
            raise RuntimeError("boom")

    store = JobStore(fakeredis.FakeAsyncRedis(decode_responses=True))
    await store.create("job-2", "consulta")
    await run_job(QueueMessage(job_id="job-2"), Boom(), store, SETTINGS)
    (root,) = [s for s in spans.get_finished_spans() if s.name == "job"]
    assert root.status.status_code.name == "ERROR"
    assert (await store.get("job-2")).status == Status.FAILED


async def test_traces_never_carry_an_email(spans):
    store = JobStore(fakeredis.FakeAsyncRedis(decode_responses=True))
    await store.create("job-3", "consulta", owner_id="abc123", owner_role="admin")
    graph = build_graph(
        AgentModels(scenarios.happy_path(), retry_delay=0), FakeRetriever(), SETTINGS
    )
    await run_job(QueueMessage(job_id="job-3"), graph, store, SETTINGS)
    await asyncio.sleep(0)
    assert "@" not in " ".join(
        str(v) for s in spans.get_finished_spans() if s.name == "job" for v in s.attributes.values()
    )
