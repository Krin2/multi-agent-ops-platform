import pytest

from ops_platform.errors import ProviderUnavailableError
from ops_platform.rag.models import ScoredChunk, VectorResult
from ops_platform.rag.rerank import RerankUnavailableError
from ops_platform.rag.retrieval import HybridRetriever, reciprocal_rank_fusion


def sc(id: str, score: float = 1.0, backend: str = "x") -> ScoredChunk:
    return ScoredChunk(id=id, text=f"texto {id}", score=score, backend=backend)


class FakeSearch:
    def __init__(self, hits: list[ScoredChunk] | Exception):
        self.hits, self.calls, self.closed = hits, [], False

    async def search(self, query, top_k, where=None):
        self.calls.append((query, top_k, where))
        if isinstance(self.hits, Exception):
            raise self.hits
        return self.hits[:top_k]

    async def aclose(self):
        self.closed = True


class FakeVector(FakeSearch):
    async def search(self, query, top_k, where=None):
        hits = await super().search(query, top_k, where)
        return VectorResult(chunks=hits, backend="fake")


class FakeReranker:
    def __init__(self, fail: Exception | None = None):
        self.fail, self.calls, self.closed = fail, [], False

    async def rerank(self, query, chunks, top_n):
        self.calls.append([c.id for c in chunks])
        if self.fail:
            raise self.fail
        return [c.model_copy(update={"score": 9.0, "backend": "rerank"}) for c in reversed(chunks)][
            :top_n
        ]

    async def aclose(self):
        self.closed = True


def retriever(vector, lexical, reranker=None, **kw) -> HybridRetriever:
    return HybridRetriever(vector, lexical, reranker, top_k=2, candidates=5, **kw)


# --- fusión -----------------------------------------------------------------------------------


def test_rrf_rewards_chunks_found_by_both_rankings():
    fused = reciprocal_rank_fusion([(1.0, [sc("a"), sc("b")]), (1.0, [sc("c"), sc("b")])])
    assert [c.id for c in fused][0] == "b"  # aparece en ambos, aunque nunca primero
    assert {c.id for c in fused} == {"a", "b", "c"} and all(c.backend == "hybrid" for c in fused)


def test_rrf_ignores_the_scale_of_each_ranking():
    small = [sc("a", 0.01), sc("b", 0.001)]
    huge = [sc("b", 900.0), sc("a", 100.0)]
    fused = reciprocal_rank_fusion([(1.0, small), (1.0, huge)])
    assert {round(c.score, 6) for c in fused} == {round(c.score, 6) for c in fused[:1]}  # empate


def test_rrf_weights_shift_the_outcome():
    vec, lex = [sc("v1"), sc("v2")], [sc("l1"), sc("l2")]
    assert reciprocal_rank_fusion([(3.0, vec), (1.0, lex)])[0].id == "v1"
    assert reciprocal_rank_fusion([(1.0, vec), (3.0, lex)])[0].id == "l1"


def test_rrf_with_empty_rankings():
    assert reciprocal_rank_fusion([(1.0, []), (1.0, [])]) == []


# --- recuperador ------------------------------------------------------------------------------


async def test_hybrid_combines_both_branches_and_trims_to_top_k():
    result = await retriever(
        FakeSearch([sc("v1"), sc("both")]), FakeSearch([sc("both"), sc("l1")])
    ).search("q")
    assert result.mode == "hybrid" and len(result.chunks) == 2
    assert result.chunks[0].id == "both" and not result.degraded and not result.reranked


async def test_filters_and_query_reach_both_branches():
    vec, lex = FakeVector([sc("a")]), FakeSearch([sc("a")])
    await retriever(vec, lex).search("pregunta", where={"product": "P"}, top_k=1)
    assert vec.calls[0][0] == lex.calls[0][0] == "pregunta"
    assert vec.calls[0][2] == lex.calls[0][2] == {"product": "P"}
    assert vec.calls[0][1] == 5  # candidatos por rama, más que el top_k


@pytest.mark.parametrize(("mode", "expected_calls"), [("vector", (1, 0)), ("lexical", (0, 1))])
async def test_single_branch_modes_only_query_that_branch(mode, expected_calls):
    vec, lex = FakeVector([sc("v")]), FakeSearch([sc("l")])
    result = await retriever(vec, lex).search("q", mode=mode)
    assert (len(vec.calls), len(lex.calls)) == expected_calls
    assert [c.id for c in result.chunks] == [mode[0]]


async def test_reranker_reorders_the_fused_candidates():
    reranker = FakeReranker()
    result = await retriever(
        FakeSearch([sc("a"), sc("b")]), FakeSearch([sc("a"), sc("b")]), reranker
    ).search("q")
    assert result.reranked and [c.id for c in result.chunks] == ["b", "a"]
    assert reranker.calls == [["a", "b"]]


async def test_rerank_can_be_skipped_per_request_and_never_runs_in_single_branch_modes():
    reranker = FakeReranker()
    r = retriever(FakeVector([sc("a")]), FakeSearch([sc("a")]), reranker)
    assert not (await r.search("q", rerank=False)).reranked
    assert not (await r.search("q", mode="vector")).reranked
    assert reranker.calls == []


async def test_a_failing_reranker_degrades_but_keeps_the_fused_order():
    reranker = FakeReranker(fail=RerankUnavailableError("cuota agotada"))
    result = await retriever(
        FakeSearch([sc("a"), sc("b")]), FakeSearch([sc("a")]), reranker
    ).search("q")
    assert result.degraded and not result.reranked
    assert result.chunks[0].id == "a" and "rerank_unavailable" in result.notes[0]


async def test_aclose_closes_every_resource():
    vec, reranker = FakeVector([]), FakeReranker()
    await retriever(vec, FakeSearch([]), reranker).aclose()
    assert vec.closed and reranker.closed


async def test_vector_unavailable_degrades_to_lexical_only():
    r = retriever(
        FakeVector(ProviderUnavailableError("sin embeddings")), FakeSearch([sc("l1"), sc("l2")])
    )
    result = await r.search("q")
    assert result.degraded and [c.id for c in result.chunks] == ["l1", "l2"]
    assert result.vector_backend is None and "vector_unavailable" in result.notes[0]


async def test_vector_mode_does_not_hide_an_outage():
    r = retriever(FakeVector(ProviderUnavailableError("caído")), FakeSearch([]))
    with pytest.raises(ProviderUnavailableError):
        await r.search("q", mode="vector")


async def test_result_reports_which_backend_answered():
    result = await retriever(FakeVector([sc("a")]), FakeSearch([sc("a")])).search("q")
    assert result.vector_backend == "fake" and not result.degraded
