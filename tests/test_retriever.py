import json
import sys
from pathlib import Path

import numpy as np
import pytest
from pypdf import PdfWriter
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "rag"))

from retriever import Retriever, _split_text, load_and_chunk_documents


class FakeEmbedder:
    model_name = "fake-embedding-model"

    def __init__(self):
        self.calls = 0

    def encode(self, texts):
        self.calls += 1
        vectors = []
        for text in texts:
            lowered = text.lower()
            if any(term in lowered for term in ("password", "login", "credential")):
                vectors.append([1.0, 0.0, 0.0])
            elif any(term in lowered for term in ("hardware", "laptop", "monitor")):
                vectors.append([0.0, 1.0, 0.0])
            else:
                vectors.append([0.0, 0.0, 1.0])
        return np.asarray(vectors, dtype=np.float32)


def _write_text_pdf(path: Path, text: str):
    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=100)
    font = writer._add_object(
        DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
    )
    resources = writer._add_object(
        DictionaryObject(
            {
                NameObject("/Font"): DictionaryObject(
                    {NameObject("/F1"): font}
                )
            }
        )
    )
    stream = DecodedStreamObject()
    safe_text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream.set_data(f"BT /F1 12 Tf 10 40 Td ({safe_text}) Tj ET".encode("ascii"))
    page[NameObject("/Resources")] = resources
    page[NameObject("/Contents")] = writer._add_object(stream)
    with path.open("wb") as file:
        writer.write(file)


def test_ingestion_supports_markdown_txt_pdf_and_relative_metadata(tmp_path):
    data_dir = tmp_path / "knowledge"
    (data_dir / "nested").mkdir(parents=True)
    (data_dir / "policy.md").write_text(
        "# Identity\nPassword reset rules.\n\n## Recovery\nUse the recovery portal.",
        encoding="utf-8",
    )
    (data_dir / "nested" / "guide.txt").write_text(
        "A plain text troubleshooting guide.", encoding="utf-8"
    )
    _write_text_pdf(data_dir / "manual.pdf", "PDF page with VPN instructions.")

    chunks = load_and_chunk_documents(str(data_dir), chunk_size=200, chunk_overlap=20)

    assert {chunk.source for chunk in chunks} == {
        "manual.pdf",
        "nested/guide.txt",
        "policy.md",
    }
    markdown_chunks = [chunk for chunk in chunks if chunk.source == "policy.md"]
    assert {chunk.section for chunk in markdown_chunks} == {"Identity", "Recovery"}
    pdf_chunk = next(chunk for chunk in chunks if chunk.source == "manual.pdf")
    assert pdf_chunk.page == 1
    assert "VPN instructions" in pdf_chunk.text
    assert all(chunk.chunk_id >= 0 for chunk in chunks)


def test_ingestion_skips_empty_duplicate_corrupt_and_unsupported_files(
    tmp_path, caplog
):
    data_dir = tmp_path / "knowledge"
    (data_dir / "nested").mkdir(parents=True)
    (data_dir / "first.txt").write_text("Same policy text.", encoding="utf-8")
    (data_dir / "nested" / "duplicate.txt").write_text(
        "Same policy text.", encoding="utf-8"
    )
    (data_dir / "empty.md").write_text("", encoding="utf-8")
    (data_dir / "bad.pdf").write_bytes(b"not a PDF")
    (data_dir / "unsupported.docx").write_bytes(b"ignored")

    chunks = load_and_chunk_documents(str(data_dir))

    assert len(chunks) == 1
    assert chunks[0].source == "first.txt"
    assert "duplicate" in caplog.text
    assert "empty" in caplog.text
    assert "unsupported" in caplog.text
    assert "corrupt PDF" in caplog.text or "unreadable knowledge file" in caplog.text


def test_chunk_overlap_and_size_configuration():
    text = "0123456789abcdefghijABCDEFGHIJ"

    chunks = _split_text(text, size=20, overlap=5)

    assert len(chunks) == 2
    assert len(chunks[0]) <= 20
    assert chunks[0][-5:] == chunks[1][:5]
    with pytest.raises(ValueError, match="smaller than chunk_size"):
        load_and_chunk_documents(".", chunk_size=10, chunk_overlap=10)
    with pytest.raises(ValueError, match="greater than zero"):
        load_and_chunk_documents(".", chunk_size=0)


def test_tfidf_baseline_and_bm25_hybrid_modes(tmp_path, monkeypatch):
    data_dir = tmp_path / "knowledge"
    data_dir.mkdir()
    (data_dir / "password.md").write_text(
        "# Password\nPassword reset and credentials.", encoding="utf-8"
    )
    (data_dir / "hardware.md").write_text(
        "# Hardware\nLaptop and monitor procurement.", encoding="utf-8"
    )
    (data_dir / "network.md").write_text(
        "# Network\nNetwork outage escalation.", encoding="utf-8"
    )

    tfidf = Retriever(str(data_dir), retrieval_mode="tfidf")
    assert tfidf.retrieve("password reset")[0].source == "password.md"

    hybrid = Retriever(
        str(data_dir),
        retrieval_mode="hybrid",
        index_dir=str(tmp_path / "index"),
        embedding_model=FakeEmbedder(),
    )
    assert hybrid.chunks[0].source == "hardware.md"
    assert hybrid._rank_bm25("monitor procurement", 3)[0][0] == 0
    monkeypatch.setattr(
        hybrid, "_search_semantic", lambda query_vector, limit: [(0, 0.9), (1, 0.8)]
    )
    monkeypatch.setattr(
        hybrid, "_rank_bm25", lambda query, limit: [(1, 3.0), (2, 2.0)]
    )

    ranked = hybrid.retrieve("password", top_k=3)

    assert ranked[0].chunk_id == 1
    assert len({chunk.chunk_id for chunk in ranked}) == len(ranked)
    assert ranked[0].fusion_score > ranked[1].fusion_score


def test_semantic_vectors_are_normalized_and_retrieved_with_faiss(tmp_path):
    data_dir = tmp_path / "knowledge"
    data_dir.mkdir()
    (data_dir / "password.md").write_text(
        "# Password\nReset login credentials safely.", encoding="utf-8"
    )
    (data_dir / "hardware.md").write_text(
        "# Hardware\nLaptop and monitor procurement.", encoding="utf-8"
    )
    model = FakeEmbedder()

    retriever = Retriever(
        str(data_dir),
        retrieval_mode="semantic",
        index_dir=str(tmp_path / "index"),
        embedding_model=model,
    )
    norms = np.linalg.norm(retriever.embedding_vectors, axis=1)

    assert np.allclose(norms, 1.0)
    assert retriever.retrieve("credential login")[0].source == "password.md"


@pytest.mark.parametrize("change", ["add", "modify", "delete"])
def test_stale_semantic_index_rebuilds_for_corpus_changes(tmp_path, change):
    data_dir = tmp_path / "knowledge"
    data_dir.mkdir()
    first_doc = data_dir / "one.txt"
    second_doc = data_dir / "two.txt"
    first_doc.write_text("Password login instructions.", encoding="utf-8")
    second_doc.write_text("Hardware laptop instructions.", encoding="utf-8")
    index_dir = tmp_path / "index"

    Retriever(
        str(data_dir),
        retrieval_mode="semantic",
        index_dir=str(index_dir),
        embedding_model=FakeEmbedder(),
    )
    if change == "add":
        (data_dir / "three.txt").write_text("VPN access instructions.", encoding="utf-8")
    elif change == "modify":
        first_doc.write_text("Password recovery instructions updated.", encoding="utf-8")
    else:
        second_doc.unlink()
    updated_model = FakeEmbedder()

    Retriever(
        str(data_dir),
        retrieval_mode="semantic",
        index_dir=str(index_dir),
        embedding_model=updated_model,
    )

    assert updated_model.calls == 1


def test_index_reuse_persists_metadata_without_reembedding(tmp_path):
    data_dir = tmp_path / "knowledge"
    data_dir.mkdir()
    (data_dir / "password.txt").write_text("Password login help.", encoding="utf-8")
    index_dir = tmp_path / "index"

    Retriever(
        str(data_dir),
        retrieval_mode="semantic",
        index_dir=str(index_dir),
        embedding_model=FakeEmbedder(),
    )
    reused_model = FakeEmbedder()
    cached = Retriever(
        str(data_dir),
        retrieval_mode="semantic",
        index_dir=str(index_dir),
        embedding_model=reused_model,
    )

    assert reused_model.calls == 0
    metadata = json.loads((index_dir / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["chunks"][0]["source"] == "password.txt"
    assert cached.retrieve("password")[0].source == "password.txt"
    assert reused_model.calls == 1


def test_empty_knowledge_base_is_safe_in_every_mode(tmp_path):
    data_dir = tmp_path / "empty"
    data_dir.mkdir()
    model = FakeEmbedder()

    retriever = Retriever(
        str(data_dir),
        retrieval_mode="hybrid",
        index_dir=str(tmp_path / "index"),
        embedding_model=model,
    )

    assert retriever.retrieve("password") == []
    assert model.calls == 0
    assert not (tmp_path / "index").exists()


def test_benchmark_is_separate_from_indexable_documents():
    repository_root = Path(__file__).resolve().parents[1]
    benchmark_path = repository_root / "benchmarks" / "retrieval_questions.json"
    payload = json.loads(benchmark_path.read_text(encoding="utf-8"))
    questions = payload["questions"]

    assert len(questions) >= 60
    assert {"exact_keyword", "paraphrased", "multi_document", "out_of_domain"} <= {
        question["category"] for question in questions
    }
    assert all(
        len(question["relevant_docs"]) >= 2
        for question in questions
        if question["category"] == "multi_document"
    )
    assert benchmark_path.parent.name == "benchmarks"
    assert "data" not in benchmark_path.relative_to(repository_root).parts
