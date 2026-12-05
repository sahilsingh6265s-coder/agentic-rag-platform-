"""
Local document ingestion and TF-IDF, semantic, and hybrid retrieval.
"""

import hashlib
import json
import logging
import math
import os
import re
from collections import Counter
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, List, Optional, Sequence, Tuple

import numpy as np
from dotenv import load_dotenv
from sklearn.feature_extraction.text import TfidfVectorizer

load_dotenv()

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = {".md", ".txt", ".pdf"}
DEFAULT_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
RRF_K = 60
DEFAULT_THRESHOLDS = {"tfidf": 0.05, "semantic": 0.35, "hybrid": 0.35}


@dataclass
class Chunk:
    text: str
    source: str
    chunk_id: int
    page: Optional[int] = None
    section: str = ""
    score: float = 0.0
    fusion_score: float = 0.0


def _configured_chunking(
    chunk_size: Optional[int], chunk_overlap: Optional[int]
) -> Tuple[int, int]:
    size = int(
        chunk_size if chunk_size is not None else os.environ.get("RAG_CHUNK_SIZE", "1000")
    )
    overlap = int(
        chunk_overlap
        if chunk_overlap is not None
        else os.environ.get("RAG_CHUNK_OVERLAP", "150")
    )
    if size < 1:
        raise ValueError("chunk_size must be greater than zero.")
    if overlap < 0 or overlap >= size:
        raise ValueError("chunk_overlap must be non-negative and smaller than chunk_size.")
    return size, overlap


def _split_sections(text: str, extension: str) -> List[Tuple[str, str, Optional[int]]]:
    if extension != ".md":
        return [("Document", text, None)]

    sections: List[Tuple[str, str, Optional[int]]] = []
    current_title = "Introduction"
    current_lines: List[str] = []
    for line in text.splitlines():
        heading = re.match(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$", line)
        if heading:
            if "\n".join(current_lines).strip():
                sections.append((current_title, "\n".join(current_lines), None))
            current_title = heading.group(1).strip()
            current_lines = [line]
        else:
            current_lines.append(line)
    if "\n".join(current_lines).strip():
        sections.append((current_title, "\n".join(current_lines), None))
    return sections


def _split_text(text: str, size: int, overlap: int) -> List[str]:
    text = text.strip()
    if not text:
        return []
    chunks: List[str] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            boundary = max(
                text.rfind("\n\n", start + size // 2, end),
                text.rfind("\n", start + size // 2, end),
                text.rfind(" ", start + size // 2, end),
            )
            if boundary > start:
                end = boundary
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(text):
            break
        next_start = max(start + 1, end - overlap)
        while next_start < end and text[next_start].isspace():
            next_start += 1
        start = next_start
    return chunks


def _read_document(path: Path) -> List[Tuple[str, str, Optional[int]]]:
    extension = path.suffix.lower()
    if extension == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path), strict=False)
        if reader.is_encrypted:
            raise ValueError("encrypted PDFs are not supported")
        pages = []
        for page_number, page in enumerate(reader.pages, start=1):
            page_text = page.extract_text() or ""
            if page_text.strip():
                pages.append((f"Page {page_number}", page_text, page_number))
        return pages

    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if extension == ".md":
        text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    return [
        (section, section_text, page)
        for section, section_text, page in _split_sections(text, extension)
    ]


def load_and_chunk_documents(
    data_dir: str,
    chunk_size: Optional[int] = None,
    chunk_overlap: Optional[int] = None,
) -> List[Chunk]:
    """Load Markdown, text, and text-based PDF files into overlapped chunks."""
    size, overlap = _configured_chunking(chunk_size, chunk_overlap)
    root = Path(data_dir).expanduser().resolve()
    if not root.is_dir():
        logger.warning("Knowledge base directory does not exist: %s", root)
        return []

    documents = sorted(
        path
        for path in root.rglob("*")
        if path.is_file() and not any(part.startswith(".") for part in path.relative_to(root).parts)
    )
    chunks: List[Chunk] = []
    seen_content = set()
    next_chunk_id = 0

    for path in documents:
        extension = path.suffix.lower()
        if extension not in SUPPORTED_EXTENSIONS:
            logger.warning("Skipping unsupported knowledge file: %s", path.relative_to(root))
            continue
        source = path.relative_to(root).as_posix()
        try:
            sections = _read_document(path)
        except (OSError, ValueError, UnicodeError) as exc:
            logger.warning("Skipping unreadable knowledge file %s: %s", source, exc)
            continue
        except Exception as exc:
            if extension != ".pdf":
                raise
            logger.warning("Skipping corrupt PDF %s: %s", source, exc)
            continue

        document_text = "\n".join(
            section_text for _, section_text, _ in sections
        ).strip()
        if not document_text:
            logger.warning("Skipping empty knowledge file: %s", source)
            continue
        content_key = hashlib.sha256(
            re.sub(r"\s+", " ", document_text).casefold().encode("utf-8")
        ).hexdigest()
        if content_key in seen_content:
            logger.warning("Skipping duplicate knowledge file: %s", source)
            continue
        seen_content.add(content_key)

        for section, section_text, page in sections:
            for chunk_text in _split_text(section_text, size, overlap):
                chunks.append(
                    Chunk(
                        text=chunk_text,
                        source=source,
                        chunk_id=next_chunk_id,
                        page=page,
                        section=section,
                    )
                )
                next_chunk_id += 1
    return chunks


def get_relevance_threshold(retrieval_mode: str) -> float:
    """Return a per-mode threshold, overridable by a shared environment value."""
    mode = retrieval_mode.lower()
    if mode not in DEFAULT_THRESHOLDS:
        raise ValueError(f"Unknown retrieval mode: {retrieval_mode}")
    raw_threshold = os.environ.get(
        f"RAG_{mode.upper()}_MIN_RELEVANCE_SCORE",
        os.environ.get("RAG_MIN_RELEVANCE_SCORE", str(DEFAULT_THRESHOLDS[mode])),
    )
    try:
        threshold = float(raw_threshold)
    except ValueError as exc:
        raise ValueError("Relevance thresholds must be numeric.") from exc
    if not math.isfinite(threshold):
        raise ValueError("Relevance thresholds must be finite.")
    return threshold


def _tokens(text: str) -> List[str]:
    return re.findall(r"\b\w+\b", text.casefold())


class BM25Index:
    """Small Okapi BM25 implementation for local keyword retrieval."""

    def __init__(self, documents: Sequence[str], k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.term_frequencies = [Counter(_tokens(document)) for document in documents]
        self.lengths = [sum(counts.values()) for counts in self.term_frequencies]
        self.document_count = len(documents)
        self.average_length = (
            sum(self.lengths) / self.document_count if self.document_count else 0.0
        )
        document_frequency = Counter()
        for counts in self.term_frequencies:
            document_frequency.update(counts.keys())
        self.idf = {
            term: math.log(
                1.0 + (self.document_count - frequency + 0.5) / (frequency + 0.5)
            )
            for term, frequency in document_frequency.items()
        }

    def scores(self, query: str) -> np.ndarray:
        output = np.zeros(self.document_count, dtype=np.float32)
        if self.document_count == 0:
            return output
        for term in _tokens(query):
            term_idf = self.idf.get(term)
            if term_idf is None:
                continue
            for index, counts in enumerate(self.term_frequencies):
                frequency = counts.get(term, 0)
                if frequency == 0:
                    continue
                length = self.lengths[index]
                denominator = frequency + self.k1 * (
                    1 - self.b + self.b * length / max(self.average_length, 1.0)
                )
                output[index] += (
                    term_idf * frequency * (self.k1 + 1) / denominator
                )
        return output


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str = DEFAULT_EMBEDDING_MODEL):
        self.model_name = model_name
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise RuntimeError(
                "Semantic retrieval requires sentence-transformers and a supported "
                "PyTorch installation. Install requirements.txt."
            ) from exc
        self.model = SentenceTransformer(model_name)

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        return self.model.encode(
            list(texts),
            convert_to_numpy=True,
            show_progress_bar=False,
        )


class Retriever:
    """Compatible local retriever with tfidf, semantic, and hybrid modes."""

    def __init__(
        self,
        data_dir: str,
        retrieval_mode: Optional[str] = None,
        chunk_size: Optional[int] = None,
        chunk_overlap: Optional[int] = None,
        index_dir: Optional[str] = None,
        embedding_model: Any = None,
        embedding_model_name: Optional[str] = None,
    ):
        self.data_dir = str(Path(data_dir).expanduser().resolve())
        self.chunk_size, self.chunk_overlap = _configured_chunking(
            chunk_size, chunk_overlap
        )
        self.retrieval_mode = (
            retrieval_mode or os.environ.get("RETRIEVAL_MODE", "hybrid")
        ).lower()
        if self.retrieval_mode not in {"tfidf", "semantic", "hybrid"}:
            raise ValueError("RETRIEVAL_MODE must be tfidf, semantic, or hybrid.")

        self.chunks = load_and_chunk_documents(
            self.data_dir, self.chunk_size, self.chunk_overlap
        )
        self.corpus = [chunk.text for chunk in self.chunks]
        self.vectorizer = None
        self.matrix = None
        if self.corpus:
            try:
                self.vectorizer = TfidfVectorizer(stop_words="english")
                self.matrix = self.vectorizer.fit_transform(self.corpus)
            except ValueError as exc:
                if "empty vocabulary" not in str(exc).lower():
                    raise
                logger.warning("Knowledge base has no indexable TF-IDF terms.")

        self.bm25 = BM25Index(self.corpus)
        self.embedding_model = embedding_model
        self.embedding_model_name = (
            embedding_model_name
            or getattr(embedding_model, "model_name", None)
            or os.environ.get("RAG_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL)
        )
        self.index_dir = Path(
            index_dir or os.environ.get("RAG_INDEX_DIR", ".rag_index")
        ).expanduser().resolve()
        self.semantic_index = None
        self.embedding_vectors = None
        if self.chunks and self.retrieval_mode in {"semantic", "hybrid"}:
            self._load_or_build_semantic_index()

    def _faiss(self):
        try:
            import faiss
        except ImportError as exc:
            raise RuntimeError(
                "Semantic retrieval requires faiss-cpu. Install requirements.txt."
            ) from exc
        return faiss

    def _corpus_fingerprint(self) -> str:
        payload = {
            "model": self.embedding_model_name,
            "chunk_size": self.chunk_size,
            "chunk_overlap": self.chunk_overlap,
            "chunks": [asdict(chunk) for chunk in self.chunks],
        }
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()

    def _cache_paths(self) -> Tuple[Path, Path]:
        return self.index_dir / "semantic.faiss", self.index_dir / "metadata.json"

    def _read_cached_index(self, fingerprint: str):
        index_path, metadata_path = self._cache_paths()
        if not index_path.is_file() or not metadata_path.is_file():
            return None
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            if (
                metadata.get("fingerprint") != fingerprint
                or metadata.get("model") != self.embedding_model_name
                or metadata.get("chunks") != [asdict(chunk) for chunk in self.chunks]
            ):
                return None
            index = self._faiss().read_index(str(index_path))
            if index.ntotal != len(self.chunks):
                return None
            vectors = np.asarray(
                index.reconstruct_n(0, index.ntotal), dtype=np.float32
            )
            if vectors.ndim != 2 or vectors.shape[0] != len(self.chunks):
                return None
            return index, vectors
        except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
            logger.warning("Ignoring invalid semantic index cache: %s", exc)
            return None

    def _encode(self, texts: Sequence[str]) -> np.ndarray:
        if self.embedding_model is None:
            self.embedding_model = SentenceTransformerEmbedder(self.embedding_model_name)
        vectors = np.asarray(
            self.embedding_model.encode(list(texts)),
            dtype=np.float32,
        )
        if vectors.ndim == 1 and len(texts) == 1:
            vectors = vectors.reshape(1, -1)
        if vectors.ndim != 2 or vectors.shape[0] != len(texts):
            raise ValueError("Embedding model returned an invalid vector shape.")
        if not np.isfinite(vectors).all():
            raise ValueError("Embedding model returned non-finite vector values.")
        faiss = self._faiss()
        vectors = np.ascontiguousarray(vectors, dtype=np.float32)
        faiss.normalize_L2(vectors)
        return vectors

    def _load_or_build_semantic_index(self) -> None:
        fingerprint = self._corpus_fingerprint()
        cached = self._read_cached_index(fingerprint)
        if cached is not None:
            self.semantic_index, self.embedding_vectors = cached
            return

        faiss = self._faiss()
        texts = [
            f"{chunk.section}\n{chunk.text}".strip() for chunk in self.chunks
        ]
        vectors = self._encode(texts)
        index = faiss.IndexFlatIP(vectors.shape[1])
        index.add(vectors)
        self.semantic_index = index
        self.embedding_vectors = vectors

        index_path, metadata_path = self._cache_paths()
        self.index_dir.mkdir(parents=True, exist_ok=True)
        temporary_index = index_path.with_suffix(".faiss.tmp")
        temporary_metadata = metadata_path.with_suffix(".json.tmp")
        faiss.write_index(index, str(temporary_index))
        metadata = {
            "fingerprint": fingerprint,
            "model": self.embedding_model_name,
            "chunks": [asdict(chunk) for chunk in self.chunks],
        }
        temporary_metadata.write_text(
            json.dumps(metadata, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        os.replace(temporary_index, index_path)
        os.replace(temporary_metadata, metadata_path)

    def _rank_tfidf(self, query: str, limit: int) -> List[Tuple[int, float]]:
        if self.vectorizer is None or self.matrix is None:
            return []
        query_vector = self.vectorizer.transform([query])
        scores = (self.matrix @ query_vector.T).toarray().ravel()
        indices = sorted(range(len(scores)), key=lambda idx: (-scores[idx], idx))
        return [(idx, float(scores[idx])) for idx in indices[:limit] if scores[idx] > 0]

    def _rank_bm25(self, query: str, limit: int) -> List[Tuple[int, float]]:
        scores = self.bm25.scores(query)
        indices = sorted(range(len(scores)), key=lambda idx: (-scores[idx], idx))
        return [(idx, float(scores[idx])) for idx in indices[:limit] if scores[idx] > 0]

    def _search_semantic(
        self, query_vector: np.ndarray, limit: int
    ) -> List[Tuple[int, float]]:
        distances, indices = self.semantic_index.search(
            query_vector, min(limit, len(self.chunks))
        )
        return [
            (int(idx), float(score))
            for idx, score in zip(indices[0], distances[0])
            if idx >= 0
        ]

    def retrieve(self, query: str, top_k: int = 3) -> List[Chunk]:
        if top_k < 1:
            raise ValueError("top_k must be greater than zero.")
        if not self.chunks or not query.strip():
            return []

        if self.retrieval_mode == "tfidf":
            ranked = self._rank_tfidf(query, top_k)
            return [replace(self.chunks[idx], score=score) for idx, score in ranked]

        if self.retrieval_mode == "semantic":
            query_vector = self._encode([query])
            ranked = self._search_semantic(query_vector, top_k)
            return [replace(self.chunks[idx], score=score) for idx, score in ranked]

        candidate_count = min(len(self.chunks), max(top_k * 3, top_k))
        query_vector = self._encode([query])
        semantic_ranked = self._search_semantic(query_vector, candidate_count)
        keyword_ranked = self._rank_bm25(query, candidate_count)
        semantic_scores = self.embedding_vectors @ query_vector[0]

        fusion_scores = Counter()
        for ranking in (semantic_ranked, keyword_ranked):
            for rank, (chunk_index, _) in enumerate(ranking, start=1):
                fusion_scores[chunk_index] += 1.0 / (RRF_K + rank)
        indices = sorted(
            fusion_scores,
            key=lambda idx: (-fusion_scores[idx], idx),
        )[:top_k]
        return [
            replace(
                self.chunks[idx],
                score=float(semantic_scores[idx]),
                fusion_score=float(fusion_scores[idx]),
            )
            for idx in indices
        ]


class BedrockRetriever:
    """
    Production retriever stub — swaps in Amazon Bedrock Knowledge Bases.
    """

    def __init__(self, knowledge_base_id: str, region: str = "ap-south-1"):
        import boto3

        self.kb_id = knowledge_base_id
        self.client = boto3.client("bedrock-agent-runtime", region_name=region)

    def retrieve(self, query: str, top_k: int = 3):
        response = self.client.retrieve(
            knowledgeBaseId=self.kb_id,
            retrievalQuery={"text": query},
            retrievalConfiguration={
                "vectorSearchConfiguration": {"numberOfResults": top_k}
            },
        )
        return response["retrievalResults"]


if __name__ == "__main__":
    repository_root = Path(__file__).resolve().parents[2]
    retriever = Retriever(data_dir=str(repository_root / "data"))
    for result in retriever.retrieve("how do I reset my password"):
        print(f"[{result.source}#{result.chunk_id}] {result.text[:100]}...")
