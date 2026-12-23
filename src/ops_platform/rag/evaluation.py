"""Evaluación de la recuperación: métricas sobre un conjunto de preguntas de referencia.

Cada pregunta indica qué chunks la responden (`relevant`). Las métricas se calculan con
relevancia binaria sobre los k primeros resultados.
"""

from __future__ import annotations

import json
import statistics
import time
from collections.abc import Sequence
from math import log2
from pathlib import Path

from pydantic import BaseModel, Field

from ops_platform.errors import OpsPlatformError
from ops_platform.rag.retrieval import HybridRetriever, Mode
from ops_platform.rag.stores import Where


class GoldQuery(BaseModel):
    id: str
    query: str
    relevant: list[str] = Field(min_length=1, description="Ids de los chunks que responden")
    where: dict[str, str | int | float | bool] | None = None


class EvalConfig(BaseModel):
    name: str
    mode: Mode
    rerank: bool = False


class MetricSet(BaseModel):
    hit_rate: float = Field(description="Fracción de preguntas con algún relevante en el top-k")
    recall: float = Field(description="Promedio de relevantes recuperados / relevantes existentes")
    precision: float = Field(description="Promedio de relevantes en el top-k / k")
    mrr: float = Field(description="Promedio de 1 / posición del primer relevante")
    ndcg: float


class ConfigResult(BaseModel):
    name: str
    k: int
    metrics: MetricSet
    latency_ms_mean: float
    latency_ms_p95: float
    degraded_queries: int = 0
    missed: list[str] = Field(default_factory=list, description="Preguntas sin ningún relevante")


def hit(retrieved: Sequence[str], relevant: set[str], k: int) -> float:
    return 1.0 if relevant & set(retrieved[:k]) else 0.0


def recall(retrieved: Sequence[str], relevant: set[str], k: int) -> float:
    return len(relevant & set(retrieved[:k])) / len(relevant)


def precision(retrieved: Sequence[str], relevant: set[str], k: int) -> float:
    return sum(1 for r in retrieved[:k] if r in relevant) / k


def reciprocal_rank(retrieved: Sequence[str], relevant: set[str], k: int) -> float:
    for position, chunk_id in enumerate(retrieved[:k], start=1):
        if chunk_id in relevant:
            return 1.0 / position
    return 0.0


def ndcg(retrieved: Sequence[str], relevant: set[str], k: int) -> float:
    dcg = sum(1 / log2(i + 1) for i, c in enumerate(retrieved[:k], start=1) if c in relevant)
    ideal = sum(1 / log2(i + 1) for i in range(1, min(k, len(relevant)) + 1))
    return dcg / ideal


def score_query(retrieved: Sequence[str], relevant: Sequence[str], k: int) -> dict[str, float]:
    if k < 1:
        raise ValueError("k debe ser al menos 1")
    rel = set(relevant)
    return {
        "hit_rate": hit(retrieved, rel, k),
        "recall": recall(retrieved, rel, k),
        "precision": precision(retrieved, rel, k),
        "mrr": reciprocal_rank(retrieved, rel, k),
        "ndcg": ndcg(retrieved, rel, k),
    }


def load_gold(path: Path) -> list[GoldQuery]:
    return [GoldQuery.model_validate(item) for item in json.loads(Path(path).read_text("utf-8"))]


def validate_gold(gold: Sequence[GoldQuery], chunk_ids: set[str]) -> None:
    """Un id de referencia que no existe hace que la pregunta sea imposible de acertar."""
    unknown = {c for g in gold for c in g.relevant if c not in chunk_ids}
    if unknown:
        raise OpsPlatformError(f"Ids de referencia inexistentes en el índice: {sorted(unknown)}")


def percentile(values: Sequence[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))] if ordered else 0.0


async def evaluate_config(
    retriever: HybridRetriever, gold: Sequence[GoldQuery], config: EvalConfig, k: int
) -> ConfigResult:
    """Las preguntas se ejecutan una a una, para que las latencias no se contaminen entre sí."""
    per_query: list[dict[str, float]] = []
    latencies: list[float] = []
    missed: list[str] = []
    degraded = 0
    for item in gold:
        where: Where | None = item.where
        started = time.perf_counter()
        result = await retriever.search(
            item.query, top_k=k, where=where, mode=config.mode, rerank=config.rerank
        )
        latencies.append((time.perf_counter() - started) * 1000)
        degraded += result.degraded
        scores = score_query([c.id for c in result.chunks], item.relevant, k)
        per_query.append(scores)
        if not scores["hit_rate"]:
            missed.append(item.id)
    metrics = {name: statistics.fmean(q[name] for q in per_query) for name in per_query[0]}
    return ConfigResult(
        name=config.name,
        k=k,
        metrics=MetricSet(**metrics),
        latency_ms_mean=statistics.fmean(latencies),
        latency_ms_p95=percentile(latencies, 0.95),
        degraded_queries=degraded,
        missed=missed,
    )


def to_markdown(results: Sequence[ConfigResult]) -> str:
    k = results[0].k if results else 0
    lines = [
        f"| Configuración | Hit@{k} | Recall@{k} | Precision@{k} | MRR | nDCG@{k} "
        "| Latencia media | p95 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        m = r.metrics
        lines.append(
            f"| {r.name} | {m.hit_rate:.2f} | {m.recall:.2f} | {m.precision:.2f} | {m.mrr:.2f} "
            f"| {m.ndcg:.2f} | {r.latency_ms_mean:.0f} ms | {r.latency_ms_p95:.0f} ms |"
        )
    return "\n".join(lines)
