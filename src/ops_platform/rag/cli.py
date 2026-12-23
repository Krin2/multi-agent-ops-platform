"""Línea de comandos del RAG.

python -m ops_platform.rag.cli ingest [--force]   indexa data/knowledge
python -m ops_platform.rag.cli status             estado de la última ingesta
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from ops_platform.errors import OpsPlatformError
from ops_platform.logging_config import configure_logging
from ops_platform.rag.chunk_store import ChunkStore
from ops_platform.rag.pipeline import IngestPipeline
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ops_platform.rag.cli", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    ingest_parser = sub.add_parser("ingest", help="indexa la base de conocimiento")
    ingest_parser.add_argument(
        "--force", action="store_true", help="reindexa aunque no haya cambios"
    )
    sub.add_parser("status", help="muestra el manifiesto de la última ingesta")
    args = parser.parse_args(argv)

    configure_logging(get_settings().log_level)
    try:
        return asyncio.run(ingest(args.force) if args.command == "ingest" else status())
    except OpsPlatformError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
