import json
from pathlib import Path

import pytest
from fpdf import FPDF

from ops_platform.rag.loaders import (
    CompositeLoader,
    JsonLoader,
    MarkdownLoader,
    PdfLoader,
    default_loader,
    parse_front_matter,
)

KNOWLEDGE = Path(__file__).resolve().parents[1] / "data" / "knowledge"


def write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def make_pdf(path: Path, pages: list[str]) -> None:
    pdf = FPDF()
    pdf.set_title("Documento de prueba")
    for text in pages:
        pdf.add_page()
        pdf.set_font("Helvetica", size=12)
        pdf.multi_cell(0, 8, text)
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(path))


def test_front_matter_is_parsed_and_removed_from_the_body():
    meta, body = parse_front_matter("---\nproduct: Cafetera\ntags: a, b ,c\n---\n# Título\ntexto")
    assert meta == {"product": "Cafetera", "tags": ["a", "b", "c"]}
    assert body == "# Título\ntexto"


def test_front_matter_cannot_override_reserved_keys():
    meta, _ = parse_front_matter("---\nsource: hack\ndoc_id: x\nproduct: P\n---\ncuerpo")
    assert meta == {"product": "P"}


def test_text_without_front_matter_is_returned_unchanged():
    assert parse_front_matter("# Solo texto") == ({}, "# Solo texto")


def test_markdown_loader_sets_ids_category_and_header_metadata(tmp_path):
    write(tmp_path, "products/a.md", "---\nproduct: A\n---\n# A\ncuerpo")
    write(tmp_path, "raiz.md", "# Raíz")
    docs = {d.metadata["doc_id"]: d for d in MarkdownLoader(tmp_path).load()}
    assert docs["products/a"].metadata["category"] == "products"
    assert docs["products/a"].metadata["product"] == "A"
    assert docs["products/a"].metadata["source"] == "products/a.md"
    assert docs["raiz"].metadata["category"] == "general"
    assert docs["products/a"].page_content == "# A\ncuerpo"


def test_json_loader_builds_one_document_per_record(tmp_path):
    records = [
        {
            "id": "R1",
            "title": "Ventas",
            "text": "320 unidades",
            "category": "ventas",
            "tags": ["x"],
        },
        {"id": "R2", "text": "sin título", "extra": {"anidado": 1}},
    ]
    write(tmp_path, "records/ventas.json", json.dumps(records))
    docs = JsonLoader(tmp_path).load()
    first, second = docs
    assert first.page_content == "# Ventas\n\n320 unidades"
    assert (
        first.metadata["doc_id"] == "records/ventas/R1" and first.metadata["category"] == "ventas"
    )
    assert first.metadata["tags"] == ["x"]
    assert second.page_content == "sin título"
    assert second.metadata["category"] == "records"  # sin category: la carpeta
    assert "extra" not in second.metadata  # los objetos anidados no son metadata válida


def test_json_loader_supports_jsonl(tmp_path):
    write(tmp_path, "datos.jsonl", '{"id": "a", "text": "uno"}\n\n{"id": "b", "text": "dos"}\n')
    assert [d.metadata["record_id"] for d in JsonLoader(tmp_path).load()] == ["a", "b"]


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ('[{"id": "a"}]', "falta el campo 'text'"),
        ('[{"id": "a", "text": "x"}, {"id": "a", "text": "y"}]', "id duplicado"),
        ('{"id": "a", "text": "x"}', "lista de objetos"),
    ],
)
def test_json_loader_rejects_invalid_records(tmp_path, content, message):
    write(tmp_path, "r.json", content)
    with pytest.raises(ValueError, match=message):
        JsonLoader(tmp_path).load()


def test_pdf_loader_records_where_each_page_starts(tmp_path):
    make_pdf(tmp_path / "suppliers" / "cat.pdf", ["Primera página.", "Segunda página."])
    loader = PdfLoader(tmp_path)
    (doc,) = loader.load()
    assert doc.metadata["doc_id"] == "suppliers/cat" and doc.metadata["category"] == "suppliers"
    assert doc.metadata["total_pages"] == 2 and doc.metadata["title"] == "Documento de prueba"
    assert [page for _, page in doc.metadata["page_map"]] == [1, 2]
    assert "Primera página." in doc.page_content and "Segunda página." in doc.page_content


def test_pdf_loader_skips_pages_without_text(tmp_path):
    make_pdf(tmp_path / "x.pdf", ["Con texto.", " "])
    loader = PdfLoader(tmp_path)
    (doc,) = loader.load()
    assert loader.skipped_pages == [("x.pdf", 2)]
    assert [page for _, page in doc.metadata["page_map"]] == [1]


def test_composite_loader_rejects_duplicate_doc_ids(tmp_path):
    write(tmp_path, "a.md", "texto")
    write(tmp_path, "a/b.json", "[]")  # no choca
    write(tmp_path, "dup.md", "uno")

    class Fake:
        def load(self):
            from langchain_core.documents import Document

            return [Document(page_content="otro", metadata={"doc_id": "dup", "source": "dup.json"})]

    with pytest.raises(ValueError, match="doc_id repetido"):
        CompositeLoader([MarkdownLoader(tmp_path), Fake()]).load()


def test_the_real_knowledge_base_loads_all_three_formats():
    docs = default_loader(KNOWLEDGE).load()
    suffixes = {d.metadata["source"].rsplit(".", 1)[-1] for d in docs}
    assert suffixes == {"md", "json", "pdf"}
    ids = [d.metadata["doc_id"] for d in docs]
    assert len(ids) == len(set(ids))
    products = {d.metadata.get("product") for d in docs}
    assert {
        "Cafetera Aroma X",
        "Molinillo Grano M",
        "Termo Calor T",
        "Balanza Precisa B",
    } <= products
