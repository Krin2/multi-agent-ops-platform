"""Línea de comandos del RAG.

python -m ops_platform.rag.cli ingest [--force]    indexa data/knowledge
python -m ops_platform.rag.cli status              estado de la última ingesta
python -m ops_platform.rag.cli evaluate [--rerank] métricas sobre data/eval/gold.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from ops_platform.errors import OpsPlatformError
from ops_platform.logging_config import configure_logging
from ops_platform.rag.chunk_store import ChunkStore
from ops_platform.rag.evaluation import (
    EvalConfig,
    evaluate_config,
    load_gold,
    to_markdown,
    validate_gold,
)
from ops_platform.rag.pipeline import IngestPipeline
from ops_platform.rag.retrieval import HybridRetriever
from ops_platform.settings import get_settings


async def ingest(force: bool) -> int:
    pipeline = IngestPipeline.from_settings(get_settings())
    try:
        report = await pipeline.run(force=force)
    finally:
        await pipeline.aclose()
    print(report.model_dump_json(indent=2))
    return 0 if all(s.ok for s in report.stores.values()) else 2  # 2: ingesta parcial


async def status() -> int:
    manifest = await ChunkStore(get_settings().index_dir).read_manifest()
    if manifest is None:
        print("Aún no se ejecutó la ingesta.", file=sys.stderr)
        return 1
    print(manifest.model_dump_json(indent=2))
    return 0


async def evaluate(k: int, gold_path: Path, with_rerank: bool, as_json: bool) -> int:
    settings = get_settings()
    if with_rerank:
        settings = settings.model_copy(update={"rerank_enabled": True})
    gold = load_gold(gold_path)
    validate_gold(gold, {c.id for c in await ChunkStore(settings.index_dir).read_chunks()})
    configs = [
        EvalConfig(name="BM25 (léxico)", mode="lexical"),
        EvalConfig(name="Vectorial", mode="vector"),
        EvalConfig(name="Híbrido (RRF)", mode="hybrid"),
    ]
    if with_rerank:
        configs.append(EvalConfig(name="Híbrido + rerank", mode="hybrid", rerank=True))
    retriever = HybridRetriever.from_settings(settings)
    try:
        results = [await evaluate_config(retriever, gold, c, k) for c in configs]
    finally:
        await retriever.aclose()
    if as_json:
        print(json.dumps([r.model_dump() for r in results], ensure_ascii=False, indent=2))
        return 0
    print(f"{len(gold)} preguntas, top-{k}\n\n{to_markdown(results)}")
    for r in results:
        if r.missed:
            print(f"\n{r.name}: sin acierto en {', '.join(r.missed)}")
        if r.degraded_queries:
            print(f"{r.name}: {r.degraded_queries} consultas degradadas")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ops_platform.rag.cli", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    ingest_parser = sub.add_parser("ingest", help="indexa la base de conocimiento")
    ingest_parser.add_argument(
        "--force", action="store_true", help="reindexa aunque no haya cambios"
    )
    sub.add_parser("status", help="muestra el manifiesto de la última ingesta")
    eval_parser = sub.add_parser("evaluate", help="mide la calidad de la recuperación")
    eval_parser.add_argument("--k", type=int, default=4, help="tamaño del top-k (por defecto 4)")
    eval_parser.add_argument("--gold", type=Path, default=Path("data/eval/gold.json"))
    eval_parser.add_argument(
        "--rerank", action="store_true", help="incluye híbrido + rerank (consume cuota)"
    )
    eval_parser.add_argument("--json", action="store_true", help="salida en JSON")
    args = parser.parse_args(argv)

    configure_logging(get_settings().log_level)
    try:
        if args.command == "ingest":
            return asyncio.run(ingest(args.force))
        if args.command == "evaluate":
            return asyncio.run(evaluate(args.k, args.gold, args.rerank, args.json))
        return asyncio.run(status())
    except OpsPlatformError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
