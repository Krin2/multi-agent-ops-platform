from langchain_core.documents import Document

from ops_platform.rag.chunking import (
    chunk_documents,
    count_tokens,
    extract_section,
    merge_small_chunks,
    start_page,
)

KW = {"chunk_size": 60, "chunk_overlap": 10}


def doc(text: str, doc_id: str = "d", **meta) -> Document:
    return Document(
        page_content=text, metadata={"doc_id": doc_id, "source": f"{doc_id}.md", **meta}
    )


def sentences(n: int, prefix: str = "frase") -> str:
    return " ".join(f"La {prefix} número {i} habla de cafeteras y molinillos." for i in range(n))


def test_chunk_ids_are_deterministic_and_positional():
    first = chunk_documents([doc(sentences(30))], **KW)
    again = chunk_documents([doc(sentences(30))], **KW)
    assert [c.id for c in first] == [c.id for c in again]
    assert [c.id for c in first] == [f"d#{i}" for i in range(len(first))]
    assert all(c.metadata["chunk_id"] == c.id for c in first)
    assert len(first) > 1


def test_chunks_respect_the_token_limit():
    chunks = chunk_documents([doc(sentences(40))], **KW)
    assert max(count_tokens(c.text) for c in chunks) <= KW["chunk_size"]


def test_short_document_stays_in_one_chunk_with_its_metadata():
    (chunk,) = chunk_documents([doc("# Título\n\ncuerpo corto", product="P")], **KW)
    assert chunk.text.startswith("# Título")
    assert chunk.metadata["product"] == "P" and chunk.metadata["section"] == "Título"


def test_sections_are_inherited_by_chunks_without_heading():
    text = "# Primera\n\n" + sentences(30) + "\n\n## Segunda\n\n" + sentences(30, "otra")
    chunks = chunk_documents([doc(text)], chunk_size=60, chunk_overlap=0)
    sections = [c.metadata.get("section") for c in chunks]
    assert sections[0] == "Primera" and "Segunda" in sections
    assert all(s is not None for s in sections)  # ninguno queda sin sección


def test_counters_restart_per_document():
    chunks = chunk_documents([doc(sentences(30), "a"), doc(sentences(30), "b")], **KW)
    assert chunks[0].id == "a#0"
    assert [c for c in chunks if c.metadata["doc_id"] == "b"][0].id == "b#0"


def test_small_chunks_are_merged_within_the_maximum():
    text = "\n\n".join(f"Párrafo breve {i} sobre café." for i in range(12))
    unmerged = chunk_documents([doc(text)], chunk_size=15, chunk_overlap=0)
    merged = chunk_documents(
        [doc(text)], chunk_size=15, chunk_overlap=0, min_tokens=12, max_tokens=40
    )
    assert len(merged) < len(unmerged)
    assert max(count_tokens(c.text) for c in merged) <= 40
    assert "".join(c.text for c in merged).replace("\n", "") == text.replace(
        "\n", ""
    )  # no se pierde nada


def test_merge_is_disabled_when_min_tokens_is_zero():
    parts = [Document(page_content="a", metadata={"start_index": 0})]
    assert merge_small_chunks(parts * 2, "aa", min_tokens=0, max_tokens=10) == parts * 2


def test_page_of_each_chunk_is_where_it_starts():
    page1, page2 = "Texto de la primera página. " * 3, "Texto de la segunda página. " * 3
    offset2 = len(page1.strip()) + 1
    document = doc(
        page1.strip() + "\n" + page2.strip(), page_map=[(0, 1), (offset2, 2)], total_pages=2
    )
    chunks = chunk_documents([document], chunk_size=20, chunk_overlap=0)
    pages = [c.metadata["page"] for c in chunks]
    assert pages[0] == 1 and pages[-1] == 2 and pages == sorted(pages)
    assert all(
        "page_map" not in c.metadata for c in chunks
    )  # no es metadata válida de una base vectorial


def test_start_page_helpers():
    page_map = [(0, 1), (100, 2), (250, 3)]
    assert [start_page(page_map, i, 9) for i in (0, 99, 100, 249, 250, 999)] == [1, 1, 2, 2, 3, 3]
    assert start_page(page_map, -1, 9) == 9


def test_extract_section():
    assert extract_section("intro\n## Garantía\ntexto", "x") == "Garantía"
    assert extract_section("sin encabezados", "previa") == "previa"
