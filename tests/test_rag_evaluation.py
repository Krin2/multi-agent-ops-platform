from pathlib import Path

import pytest

from ops_platform.errors import OpsPlatformError
from ops_platform.rag.chunking import chunk_documents
from ops_platform.rag.evaluation import (
    EvalConfig,
    GoldQuery,
    evaluate_config,
    load_gold,
    ndcg,
    percentile,
    score_query,
    to_markdown,
    validate_gold,
)
from ops_platform.rag.loaders import default_loader
from ops_platform.rag.models import ScoredChunk
from ops_platform.rag.retrieval import SearchResult

ROOT = Path(__file__).resolve().parents[1]


def test_perfect_ranking_scores_one():
    s = score_query(["a", "x", "y", "z"], ["a"], 4)
    assert s == {"hit_rate": 1.0, "recall": 1.0, "precision": 0.25, "mrr": 1.0, "ndcg": 1.0}


def test_miss_scores_zero():
    assert set(score_query(["x", "y"], ["a"], 2).values()) == {0.0}


def test_mrr_uses_the_position_of_the_first_relevant():
    assert score_query(["x", "a", "b"], ["a", "b"], 3)["mrr"] == 0.5


def test_recall_is_the_fraction_of_relevant_found():
    assert score_query(["a", "x", "y"], ["a", "b"], 3)["recall"] == 0.5


def test_ndcg_penalizes_late_hits_and_is_ideal_when_all_relevant_lead():
    late = ndcg(["x", "a"], {"a"}, 2)
    assert 0 < late < 1
    assert ndcg(["a", "b", "x"], {"a", "b"}, 3) == pytest.approx(1.0)


def test_results_beyond_k_are_ignored():
    assert score_query(["x", "a"], ["a"], 1)["hit_rate"] == 0.0


def test_k_must_be_positive():
    with pytest.raises(ValueError):
        score_query(["a"], ["a"], 0)


def test_percentile():
    assert percentile([], 0.95) == 0.0
    assert percentile([5.0, 1.0, 3.0, 2.0, 4.0], 0.95) == 5.0


class FakeRetriever:
    def __init__(self, answers: dict[str, list[str]], degraded: bool = False):
        self.answers, self.degraded, self.calls = answers, degraded, []

    async def search(self, query, *, top_k, where, mode, rerank):
        self.calls.append((query, top_k, where, mode, rerank))
        chunks = [ScoredChunk(id=i, text="", score=1.0) for i in self.answers[query]]
        return SearchResult(query=query, mode=mode, chunks=chunks, degraded=self.degraded)


GOLD = [
    GoldQuery(id="q1", query="uno", relevant=["a"]),
    GoldQuery(id="q2", query="dos", relevant=["b"], where={"category": "x"}),
]


async def test_evaluate_config_averages_metrics_and_lists_misses():
    retriever = FakeRetriever({"uno": ["a", "z"], "dos": ["z", "y"]})
    result = await evaluate_config(retriever, GOLD, EvalConfig(name="c", mode="vector"), k=2)
    assert result.metrics.hit_rate == 0.5 and result.metrics.mrr == 0.5
    assert result.missed == ["q2"] and result.k == 2
    assert retriever.calls[1] == ("dos", 2, {"category": "x"}, "vector", False)
    assert result.latency_ms_mean >= 0


async def test_degraded_queries_are_counted():
    retriever = FakeRetriever({"uno": ["a"], "dos": ["b"]}, degraded=True)
    result = await evaluate_config(
        retriever, GOLD, EvalConfig(name="c", mode="hybrid", rerank=True), 4
    )
    assert result.degraded_queries == 2 and retriever.calls[0][4] is True


def test_validate_gold_rejects_unknown_ids():
    validate_gold(GOLD, {"a", "b"})
    with pytest.raises(OpsPlatformError, match="'b'"):
        validate_gold(GOLD, {"a"})


def test_markdown_table_has_a_row_per_configuration():
    from ops_platform.rag.evaluation import ConfigResult, MetricSet

    m = MetricSet(hit_rate=1, recall=1, precision=0.25, mrr=1, ndcg=1)
    table = to_markdown(
        [ConfigResult(name="Híbrido", k=4, metrics=m, latency_ms_mean=12, latency_ms_p95=20)]
    )
    assert "Hit@4" in table and "| Híbrido | 1.00 |" in table and "12 ms" in table


def test_the_gold_set_only_references_chunks_that_exist_in_the_real_corpus():
    """Si cambia el corpus o el chunking, esta prueba avisa de preguntas de referencia obsoletas."""
    docs = default_loader(ROOT / "data" / "knowledge").load()
    chunks = chunk_documents(docs, chunk_size=600, chunk_overlap=80, min_tokens=200, max_tokens=800)
    gold = load_gold(ROOT / "data" / "eval" / "gold.json")
    validate_gold(gold, {c.id for c in chunks})
    assert len(gold) >= 20 and len({g.id for g in gold}) == len(gold)
