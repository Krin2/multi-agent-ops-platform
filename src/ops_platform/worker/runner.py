"""Ejecución de un job: toma el mensaje, corre el grafo y deja resultado o error en Redis.

Estados: PENDING → RUNNING → DONE | FAILED | REJECTED, y RUNNING → WAITING_APPROVAL → PENDING
(aprobación) → RUNNING cuando el grafo se pausa en un nodo de aprobación humana.

Cualquier excepción deja el job en FAILED con el error guardado: quien consulta siempre llega a
un estado terminal o a WAITING_APPROVAL.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from langchain_core.callbacks import UsageMetadataCallbackHandler
from langgraph.types import Command

from ops_platform.graph import initial_state
from ops_platform.infra import JobStore, QueueMessage, Status
from ops_platform.languages import msg
from ops_platform.observability import record_result, record_usage, trace_job
from ops_platform.settings import Settings
from ops_platform.worker.usage import merge, summarize

logger = logging.getLogger(__name__)


async def _heartbeat(store: JobStore, job_id: str) -> None:
    while True:
        await store.beat(job_id)
        await asyncio.sleep(store.lease_seconds / 3)


def _error_text(error: BaseException) -> str:
    return f"{type(error).__name__}: {error}"[:1000]


async def run_job(
    message: QueueMessage, graph, store: JobStore, settings: Settings, reindex=None
) -> None:
    """`reindex` es `async (force) -> KnowledgeStatus`; solo lo usan los jobs de reindexado."""
    job_id = message.job_id
    job = await store.get(job_id)
    if job is None:
        logger.warning("Job inexistente; se descarta", extra={"job_id": job_id})
        return
    if not await store.transition(job_id, {Status.PENDING}, Status.RUNNING):
        logger.warning("Job fuera de PENDING; se descarta", extra={"job_id": job_id})
        return

    heartbeat = asyncio.create_task(_heartbeat(store, job_id))
    try:
        if message.kind == "reindex":
            await _run_reindex(message, job_id, store, settings, reindex, job.language)
            return
        graph_input = (
            Command(resume=message.decision)
            if message.kind == "resume"
            else initial_state(job.query, job.language)
        )
        # El hilo del checkpointer es la conversación: así una repregunta ve el contexto anterior.
        thread_id = job.conversation_id or job_id
        meter = UsageMetadataCallbackHandler()
        config = {"configurable": {"thread_id": thread_id}, "callbacks": [meter]}
        with trace_job(
            job_id,
            job.query,
            message.kind,
            user_id=job.owner_id,
            user_role=job.owner_role,
            session_id=thread_id,
        ) as span:
            result = await asyncio.wait_for(
                graph.ainvoke(graph_input, config), timeout=settings.job_timeout_seconds
            )
            usage = merge(job.usage, summarize(meter.usage_metadata, settings.llm_prices))
            record_usage(span, usage)
            interrupts = result.get("__interrupt__")
            if interrupts:
                record_result(span, Status.WAITING_APPROVAL.value, "ESPERANDO APROBACIÓN HUMANA")
                await store.update(
                    job_id,
                    status=Status.WAITING_APPROVAL,
                    pending_approval=interrupts[0].value,
                    usage=usage,
                )
                return
            approval = result.get("approval")
            rejected = bool(approval) and not approval["approved"]
            final = Status.REJECTED if rejected else Status.DONE
            record_result(span, final.value, result["final_answer"])
        await store.update(
            job_id,
            status=final,
            result=result["final_answer"],
            approval=approval,
            order=result.get("order"),
            usage=usage,
        )
    except asyncio.CancelledError:
        await store.update(job_id, status=Status.FAILED, error=msg("worker_stopped", job.language))
        raise
    except TimeoutError:
        await store.update(
            job_id,
            status=Status.FAILED,
            error=msg("timeout", job.language, seconds=settings.job_timeout_seconds),
        )
    except Exception as error:  # el job nunca debe quedar en RUNNING
        logger.exception("Job fallido", extra={"job_id": job_id})
        await store.update(job_id, status=Status.FAILED, error=_error_text(error))
    finally:
        heartbeat.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await heartbeat
        await store.release(job_id)


async def _run_reindex(
    message, job_id: str, store: JobStore, settings: Settings, reindex, language: str = "es"
) -> None:
    """Reindexa la base de conocimiento y publica su estado para `GET /kb/status`."""
    if reindex is None:
        raise RuntimeError("Este worker no puede reindexar.")
    force = bool((message.decision or {}).get("force"))
    kb = await asyncio.wait_for(reindex(force), timeout=settings.job_timeout_seconds)
    kb.last_job_id = job_id
    await store.set_kb_status(kb)
    failed = [name for name, s in kb.stores.items() if not s.get("ok")]
    summary = msg("reindex_summary", language, chunks=kb.chunks, documents=kb.documents)
    if failed:
        summary += " " + msg("reindex_failed_stores", language, stores=", ".join(failed))
    await store.update(job_id, status=Status.DONE, result=summary)


async def worker_loop(
    graph,
    store: JobStore,
    settings: Settings,
    stop: asyncio.Event | None = None,
    reindex=None,
) -> None:
    """Toma jobs de la cola, hasta `worker_concurrency` a la vez."""
    stop = stop or asyncio.Event()
    slots = asyncio.Semaphore(settings.worker_concurrency)
    running: set[asyncio.Task] = set()

    def finished(task: asyncio.Task) -> None:
        running.discard(task)
        slots.release()

    while not stop.is_set():
        await slots.acquire()
        message = await store.dequeue(timeout=1)
        if message is None:
            slots.release()
            continue
        task = asyncio.create_task(run_job(message, graph, store, settings, reindex))
        running.add(task)
        task.add_done_callback(finished)
    await asyncio.gather(*running, return_exceptions=True)
