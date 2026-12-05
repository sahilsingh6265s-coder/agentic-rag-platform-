"""Run the labeled retrieval benchmark and export per-query/aggregate metrics."""

import argparse
import csv
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import List

from retriever import Retriever, get_relevance_threshold


MODES = ("tfidf", "semantic", "hybrid")
K_VALUES = (1, 3, 5)


def _evaluate_mode(
    mode: str,
    questions: List[dict],
    data_dir: Path,
    index_dir: Path,
) -> tuple[dict, List[dict]]:
    init_start = time.perf_counter()
    retriever = Retriever(
        str(data_dir),
        retrieval_mode=mode,
        index_dir=str(index_dir),
    )
    initialization_seconds = time.perf_counter() - init_start
    threshold = get_relevance_threshold(mode)
    if questions:
        retriever.retrieve(questions[0]["query"], top_k=5)
    rows = []

    for question in questions:
        started = time.perf_counter()
        chunks = retriever.retrieve(question["query"], top_k=5)
        latency_seconds = time.perf_counter() - started
        expected = set(question["relevant_docs"])
        ranked_sources = [chunk.source for chunk in chunks]
        metrics = {}
        if not question["out_of_domain"]:
            for k in K_VALUES:
                metrics[f"recall_at_{k}"] = (
                    len(expected.intersection(ranked_sources[:k])) / len(expected)
                    if expected
                    else 0.0
                )
            metrics["mrr"] = next(
                (
                    1.0 / rank
                    for rank, source in enumerate(ranked_sources, start=1)
                    if source in expected
                ),
                0.0,
            )
            metrics["precision_at_5"] = (
                sum(source in expected for source in ranked_sources[:5]) / 5.0
            )
        else:
            metrics = {
                "recall_at_1": None,
                "recall_at_3": None,
                "recall_at_5": None,
                "mrr": None,
                "precision_at_5": None,
            }

        rejected = not chunks or max(chunk.score for chunk in chunks) < threshold
        row = {
            "mode": mode,
            "question_id": question["id"],
            "category": question["category"],
            "query": question["query"],
            "relevant_docs": question["relevant_docs"],
            "retrieved_docs": ranked_sources,
            "out_of_domain": question["out_of_domain"],
            "rejected": rejected,
            "relevance_threshold": threshold,
            "latency_seconds": latency_seconds,
            **metrics,
        }
        rows.append(row)

    in_domain_rows = [row for row in rows if not row["out_of_domain"]]
    ood_rows = [row for row in rows if row["out_of_domain"]]
    metric_names = (
        "recall_at_1",
        "recall_at_3",
        "recall_at_5",
        "mrr",
        "precision_at_5",
    )
    summary = {
        "mode": mode,
        "question_count": len(rows),
        "in_domain_count": len(in_domain_rows),
        "out_of_domain_count": len(ood_rows),
        "mean_latency_seconds": sum(row["latency_seconds"] for row in rows)
        / max(len(rows), 1),
        "initialization_seconds": initialization_seconds,
        "out_of_domain_rejection_accuracy": sum(
            row["rejected"] for row in ood_rows
        )
        / max(len(ood_rows), 1),
        "metrics": {
            metric: sum(row[metric] for row in in_domain_rows)
            / max(len(in_domain_rows), 1)
            for metric in metric_names
        },
        "relevance_threshold": threshold,
    }
    return summary, rows


def run_benchmark(
    questions_path: Path,
    data_dir: Path,
    index_dir: Path,
    output_dir: Path,
) -> dict:
    payload = json.loads(questions_path.read_text(encoding="utf-8"))
    questions = payload["questions"]
    if len(questions) < 60:
        raise ValueError("The retrieval benchmark must contain at least 60 questions.")
    categories = {question["category"] for question in questions}
    required_categories = {
        "exact_keyword",
        "paraphrased",
        "multi_document",
        "out_of_domain",
    }
    if not required_categories.issubset(categories):
        raise ValueError("The benchmark is missing a required question category.")
    for question in questions:
        if question["out_of_domain"] != (question["category"] == "out_of_domain"):
            raise ValueError(f"Inconsistent OOD label for {question['id']}.")
        if question["category"] == "multi_document" and len(question["relevant_docs"]) < 2:
            raise ValueError(f"Multi-document question {question['id']} needs 2+ labels.")

    repository_root = Path(__file__).resolve().parents[2]

    def display_path(path: Path) -> str:
        try:
            return path.resolve().relative_to(repository_root).as_posix()
        except ValueError:
            return path.resolve().as_posix()

    summaries: List[dict] = []
    all_rows: List[dict] = []
    for mode in MODES:
        summary, rows = _evaluate_mode(mode, questions, data_dir, index_dir)
        summaries.append(summary)
        all_rows.extend(rows)

    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "retrieval_benchmark.json"
    csv_path = output_dir / "retrieval_benchmark.csv"
    result = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "benchmark": display_path(questions_path),
        "corpus": display_path(data_dir),
        "question_count": len(questions),
        "description": payload.get("description", ""),
        "summaries": summaries,
        "results": all_rows,
    }
    json_path.write_text(
        json.dumps(result, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    fieldnames = [
        "mode",
        "question_id",
        "category",
        "query",
        "relevant_docs",
        "retrieved_docs",
        "out_of_domain",
        "rejected",
        "relevance_threshold",
        "latency_seconds",
        "recall_at_1",
        "recall_at_3",
        "recall_at_5",
        "mrr",
        "precision_at_5",
    ]
    with csv_path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        for row in all_rows:
            csv_row = dict(row)
            csv_row["relevant_docs"] = ";".join(row["relevant_docs"])
            csv_row["retrieved_docs"] = ";".join(row["retrieved_docs"])
            writer.writerow(csv_row)

    return result


def main() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--questions",
        type=Path,
        default=repository_root / "benchmarks" / "retrieval_questions.json",
    )
    parser.add_argument("--data-dir", type=Path, default=repository_root / "data")
    parser.add_argument(
        "--index-dir",
        type=Path,
        default=Path(os.environ.get("RAG_INDEX_DIR", str(repository_root / ".rag_index"))),
    )
    parser.add_argument("--output-dir", type=Path, default=repository_root / "reports")
    args = parser.parse_args()

    result = run_benchmark(
        args.questions.resolve(),
        args.data_dir.resolve(),
        args.index_dir.resolve(),
        args.output_dir.resolve(),
    )
    print(json.dumps(result["summaries"], indent=2))
    print(f"Per-query results: {args.output_dir.resolve() / 'retrieval_benchmark.csv'}")
    print(f"Full results: {args.output_dir.resolve() / 'retrieval_benchmark.json'}")


if __name__ == "__main__":
    main()
