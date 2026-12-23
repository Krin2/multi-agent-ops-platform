"""Ejecuta el grafo desde la terminal: `python -m ops_platform.ask "¿pregunta?"`."""

import asyncio
import sys

from ops_platform.agents.models import AgentModels
from ops_platform.agents.state import initial_state
from ops_platform.graph.builder import build_graph
from ops_platform.logging_config import configure_logging
from ops_platform.rag.retrieval import HybridRetriever
from ops_platform.settings import get_settings


async def main(query: str) -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    retriever = HybridRetriever.from_settings(settings)
    try:
        graph = build_graph(AgentModels.from_settings(settings), retriever, settings)
        async for update in graph.astream(initial_state(query), stream_mode="updates"):
            for node, change in update.items():
                detail = change.get("feedback") or ""
                print(f"[{node}] {detail}", file=sys.stderr)
                if change.get("final_answer"):
                    print(change["final_answer"])
    finally:
        await retriever.aclose()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit('Uso: python -m ops_platform.ask "pregunta"')
    asyncio.run(main(" ".join(sys.argv[1:])))
