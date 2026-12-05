"""Build or reuse the local semantic index for the configured corpus."""

import argparse
import os
from pathlib import Path

from retriever import Retriever


def main() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=repository_root / "data")
    parser.add_argument(
        "--index-dir",
        type=Path,
        default=Path(os.environ.get("RAG_INDEX_DIR", str(repository_root / ".rag_index"))),
    )
    parser.add_argument(
        "--mode",
        choices=("tfidf", "semantic", "hybrid"),
        default=os.environ.get("RETRIEVAL_MODE", "hybrid"),
        help="Semantic and hybrid modes build or reuse the FAISS index.",
    )
    args = parser.parse_args()

    retriever = Retriever(
        str(args.data_dir.resolve()),
        retrieval_mode=args.mode,
        index_dir=str(args.index_dir.resolve()),
    )
    print(f"Mode: {retriever.retrieval_mode}")
    print(f"Documents/chunks indexed: {len({c.source for c in retriever.chunks})}/{len(retriever.chunks)}")
    if retriever.semantic_index is not None:
        print(f"FAISS vectors: {retriever.semantic_index.ntotal}")
        print(f"Index directory: {args.index_dir.resolve()}")
    else:
        print("No semantic index was needed for TF-IDF mode.")


if __name__ == "__main__":
    main()
