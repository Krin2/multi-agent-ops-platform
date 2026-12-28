"""Persistencia con Redis Stack real. Se omite si no hay servidor (`REDIS_TEST_URL`)."""

import os

import pytest
from redis.asyncio import Redis

import scenarios
from conftest import make_settings
from fakes import FakeRetriever
from ops_platform.graph import AgentModels, build_graph, initial_state
from ops_platform.worker.checkpointing import open_checkpointer

URL = os.environ.get("REDIS_TEST_URL", "redis://localhost:16379/0")
pytestmark = pytest.mark.integration


@pytest.fixture
async def settings():
    redis = Redis.from_url(URL)
    try:
        await redis.ping()
        modules = {m[b"name"].lower() for m in await redis.module_list()}
    except Exception:
        pytest.skip("No hay Redis disponible")
    finally:
        await redis.aclose()
    if not {b"search", b"rejson", b"json"} & modules:
        pytest.skip("Se necesita Redis Stack (RediSearch y RedisJSON)")
    return make_settings(redis_url=URL)


def graph_for(saver, settings):
    models = AgentModels(scenarios.happy_path(), retry_delay=0)
    return build_graph(models, FakeRetriever(), settings, checkpointer=saver)


async def test_state_survives_a_new_checkpointer_connection(settings):
    """Simula un reinicio del worker: otra conexión lee el estado que dejó la anterior."""
    thread = {"configurable": {"thread_id": "persist-" + os.urandom(4).hex()}}
    async with open_checkpointer(settings) as first:
        await graph_for(first, settings).ainvoke(initial_state(scenarios.QUERY), thread)

    async with open_checkpointer(settings) as second:  # conexión y objetos nuevos
        saved = await graph_for(second, settings).aget_state(thread)
        assert saved.values["task_completed"] is True
        assert "VEN-AROMA" in saved.values["final_answer"]
        other = await graph_for(second, settings).aget_state(
            {"configurable": {"thread_id": "persist-other"}}
        )
        assert other.values == {}


async def test_approval_survives_a_worker_restart(settings):
    """El job se pausa, el worker "se reinicia" (otro saver) y la aprobación lo completa."""
    from ops_platform.infra import JobStore, QueueMessage, Status
    from ops_platform.worker.runner import run_job
    from test_hitl import ORDER_QUERY, critical_model

    redis = Redis.from_url(URL, decode_responses=True)
    store = JobStore(redis)
    job_id = "restart-test-" + os.urandom(4).hex()
    await store.create(job_id, ORDER_QUERY)
    try:
        async with open_checkpointer(settings) as saver:
            graph = build_graph(
                AgentModels(critical_model(), retry_delay=0),
                FakeRetriever(),
                settings,
                checkpointer=saver,
            )
            await run_job(QueueMessage(job_id=job_id), graph, store, settings)
        paused = await store.get(job_id)
        assert paused.status == Status.WAITING_APPROVAL
        assert paused.pending_approval["proposal"]["total_cost_usd"] == 6800.0

        await store.transition(job_id, {Status.WAITING_APPROVAL}, Status.PENDING)
        decision = {"approved": True, "comment": "ok"}
        async with open_checkpointer(settings) as saver:  # worker nuevo, sin memoria previa
            graph = build_graph(
                AgentModels(scenarios.happy_path(), retry_delay=0),
                FakeRetriever(),
                settings,
                checkpointer=saver,
            )
            await run_job(
                QueueMessage(job_id=job_id, kind="resume", decision=decision),
                graph,
                store,
                settings,
            )
        done = await store.get(job_id)
        assert done.status == Status.DONE and done.order["status"] == "EMITIDA"
    finally:
        await redis.delete(JobStore.key(job_id))
        await redis.aclose()
