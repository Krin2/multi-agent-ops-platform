"""Proceso worker: `python -m ops_platform.worker`."""

import asyncio
import contextlib
import logging

from ops_platform.graph import AgentModels, build_graph
from ops_platform.infra import JobStore, create_redis
from ops_platform.logging_config import configure_logging
from ops_platform.observability import flush, init_tracing
from ops_platform.rag.retrieval import HybridRetriever
from ops_platform.settings import get_settings
from ops_platform.worker.checkpointing import open_checkpointer
from ops_platform.worker.knowledge import current_status, make_reindexer
from ops_platform.worker.runner import worker_loop

logger = logging.getLogger("ops_platform.worker")


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    init_tracing(settings)
    redis = create_redis(settings)
    store = JobStore(redis, settings.job_ttl_seconds, settings.lease_seconds)
    retriever = HybridRetriever.from_settings(settings)
    try:
        async with open_checkpointer(settings) as saver:
            graph = build_graph(
                AgentModels.from_settings(settings), retriever, settings, checkpointer=saver
            )
            logger.info("Worker listo", extra={"concurrency": settings.worker_concurrency})
            await store.set_kb_status(await current_status(settings))
            await worker_loop(graph, store, settings, reindex=make_reindexer(settings))
    finally:
        flush()
        await retriever.aclose()
        await redis.aclose()


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main())
