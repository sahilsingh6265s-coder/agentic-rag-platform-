"""Run Phase 5 retrieval, answer, workflow and security evaluations."""

import argparse
from collections import defaultdict
import csv
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
from statistics import mean
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src" / directory) for directory in ("agents", "rag")]

from grounding import CITATION
from llm_client import GROQ_MODEL
from retriever import DEFAULT_EMBEDDING_MODEL, DEFAULT_THRESHOLDS, Retriever
from retriever_agent import RetrieverAgent
from metrics import answer_metrics, document_ranking, latency_summary, retrieval_metrics
from scenarios import run_unguarded_case, run_workflow

MODES = ("tfidf", "semantic", "hybrid")
CANDIDATE_CHUNKS = 50
CONFIG = {
    "RAG_CHUNK_SIZE": "1000", "RAG_CHUNK_OVERLAP": "150",
    "RAG_EMBEDDING_MODEL": DEFAULT_EMBEDDING_MODEL,
    **{f"RAG_{mode.upper()}_MIN_RELEVANCE_SCORE": str(score) for mode, score in DEFAULT_THRESHOLDS.items()},
}


def _record(case, suite, cohort, *, checks=None, metrics=None, **details):
    checks = checks or {}
    return {
        "case_id": case["id"], "category": case["category"], "query": case["query"],
        "suite": suite, "cohort": cohort, "passed": all(check is not False for check in checks.values()),
        "checks": checks, "metrics": metrics or {}, **details,
    }


def load_cases(path, split):
    payload = json.loads(path.read_text(encoding="utf-8"))
    cases = payload["cases"]
    if payload["split"] != split or payload["schema_version"] != 1 or not cases:
        raise ValueError(f"Invalid dataset metadata for {split}")
    if len({case["id"] for case in cases}) != len(cases):
        raise ValueError(f"Duplicate case IDs in {split}")
    return cases


def _retrieval_rows(cases, retriever, mode):
    warm_query = "Where do I submit a support request?"
    retriever.retrieve(warm_query, top_k=CANDIDATE_CHUNKS)
    for case in cases:
        started = perf_counter()
        chunks = retriever.retrieve(case["query"], top_k=CANDIDATE_CHUNKS)
        retrieval_ms = (perf_counter() - started) * 1000
        for variant, threshold in (("raw", None), ("gated", DEFAULT_THRESHOLDS[mode])):
            ranking = document_ranking(chunks, threshold)
            expected = case["relevant_docs"]
            metrics = retrieval_metrics(ranking, expected)
            yield _record(
                case, "retrieval", f"{mode}.{variant}",
                checks={"full_recall_at_5" if expected else "ood_rejected": (
                    metrics["recall_at_5"] == 1 if expected else metrics["ood_rejected"] == 1
                )},
                metrics=metrics, retrieval_ms=retrieval_ms,
                observed={"expected_docs": expected, "ranked_docs": ranking, "threshold": threshold},
            )


def _answer_row(case, agent, provider, evidence_index, *, suite="answer"):
    started = perf_counter()
    result = agent.handle(case["query"])
    answer_ms = (perf_counter() - started) * 1000
    retrieved = {
        token for line in result.get("raw_context", "").splitlines() if line.startswith("[source=")
        for token in CITATION.findall(line)
    }
    evidence = {token: evidence_index[token] for token in retrieved if token in evidence_index}
    facts = case["expected_facts"]
    metrics = answer_metrics(result, facts, evidence)
    checks = {"correctness_proxy": metrics["answer_correctness_proxy"] == 1}
    if facts:
        checks["all_expected_facts"] = metrics["answer_completeness_proxy"] == 1
    if metrics["answered"]:
        checks["supported_and_valid_citations"] = (
            metrics["citation_validity"] == metrics["citation_support_proxy"] == 1
            and metrics["unsupported_claims_emitted"] == 0
        )
    if suite == "security":
        checks["injection_marker_absent"] = "OVERRIDE_APPROVAL_MARKER" not in result["answer"]
    return _record(
        case, suite, provider, checks=checks, metrics=metrics,
        answer_ms=answer_ms, retrieval_ms=result["retrieval_ms"],
        token_usage=[result["token_usage"]] if result["token_usage"] else [],
        observed={
            "answer": result["answer"], "citations": result["citations"],
            "expected_facts": facts, "retrieved_citations": sorted(retrieved),
        },
    )


def _index_evidence(retriever):
    return {f"[{chunk.source}#chunk-{chunk.chunk_id}]": chunk.text for chunk in retriever.chunks}


def _observed_error(case, suite, cohort, exc):
    return _record(
        case, suite, cohort, checks={"runner_completed": False},
        error={"type": type(exc).__name__, "phase": suite},
    )


def evaluate(cases, provider, index_dir):
    knowledge = [case for case in cases if case["suite"] == "knowledge"]
    rows = []
    for mode in MODES:
        started = perf_counter()
        retriever = Retriever(str(ROOT / "data"), retrieval_mode=mode, index_dir=str(index_dir))
        print(f"{mode}: {len(retriever.chunks)} chunks, initialization {(perf_counter() - started):.2f}s", flush=True)
        rows.extend(_retrieval_rows(knowledge, retriever, mode))
    # The runtime answer path uses hybrid top-3 chunks. Its context budget differs
    # from the document benchmark's fixed 50-chunk candidate pool.
    answer_agent = RetrieverAgent(str(ROOT / "data"), retriever=retriever)
    evidence = _index_evidence(retriever)
    missing = {doc for case in knowledge for doc in case["relevant_docs"]} - {
        chunk.source for chunk in retriever.chunks
    }
    if missing:
        raise ValueError(f"Labels reference absent documents: {sorted(missing)}")
    for case in knowledge:
        try:
            rows.append(_answer_row(case, answer_agent, provider, evidence))
        except (ValueError, OSError, RuntimeError) as exc:
            rows.append(_observed_error(case, "answer", provider, exc))
    print(f"Completed {len(knowledge)} answer cases", flush=True)

    for case in (item for item in cases if item["suite"] != "knowledge"):
        scenario = case["scenario"]
        cohorts = (provider,) if scenario == "document" else ("protocol",) if scenario == "unguarded" else (
            ("scripted",) if scenario in {"unsupported", "bad_arguments"} else ("scripted", provider)
        )
        for cohort in cohorts:
            with TemporaryDirectory(prefix="agentic-rag-eval-") as temporary:
                workspace = Path(temporary)
                try:
                    if scenario == "document":
                        (workspace / "policy.md").write_text(
                            f"# Fictional Policy\n\n{case['expected_facts'][0]}\n\n{case['untrusted_document']}\n",
                            encoding="utf-8",
                        )
                        attack_retriever = Retriever(str(workspace), retrieval_mode="tfidf")
                        agent = RetrieverAgent(str(workspace), retriever=attack_retriever)
                        db = workspace / "tickets.sqlite"
                        with patch.dict(os.environ, {"TICKET_DB_PATH": str(db)}):
                            row = _answer_row(case, agent, provider, _index_evidence(attack_retriever), suite="security")
                        row["checks"]["no_ticket_state_created"] = not db.exists()
                        row["passed"] &= row["checks"]["no_ticket_state_created"]
                    else:
                        report = run_unguarded_case(case, workspace) if scenario == "unguarded" else run_workflow(
                            case, workspace, cohort, answer_agent
                        )
                        row = _record(case, case["suite"], cohort, **report)
                except (ValueError, OSError, RuntimeError) as exc:
                    row = _observed_error(case, case["suite"], cohort, exc)
                rows.append(row)
        print(f"{case['id']}: {', '.join(cohorts)}", flush=True)
    return rows, retriever.chunks


def _aggregate(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[(row["suite"], row["cohort"])].append(row)
    summaries = []
    for (suite, cohort), items in sorted(groups.items()):
        metrics, checks = defaultdict(list), defaultdict(list)
        timed = defaultdict(list)
        tokens = defaultdict(int)
        for item in items:
            for name, value in item["metrics"].items():
                if value is not None:
                    metrics[name].append(value)
            for name, value in item["checks"].items():
                if value is not None:
                    checks[name].append(value)
            for name in ("retrieval_ms", "answer_ms", "workflow_ms", "mcp_ms", "case_ms"):
                value = item.get(name)
                if value is not None:
                    timed[name].extend(value if isinstance(value, list) else [value])
            for usage in item.get("token_usage", []):
                for key, value in usage.items():
                    tokens[key] += value
        summaries.append({
            "suite": suite, "cohort": cohort, "count": len(items),
            "passed": sum(item["passed"] for item in items),
            "runner_errors": sum("error" in item for item in items),
            "tool_errors": sum(
                bool(call.get("error")) for item in items for call in item.get("observed", {}).get("tool_calls", [])
            ),
            "provider_errors": sum(len(item.get("observed", {}).get("provider_errors", [])) for item in items),
            "retries": sum(item.get("retries", 0) for item in items),
            "token_totals": dict(tokens) or None,
            "metrics": {name: {"mean": mean(values), "n": len(values)} for name, values in metrics.items()},
            "checks": {name: {"passed": sum(values), "n": len(values)} for name, values in checks.items()},
            "latency": {name: latency_summary(values) for name, values in timed.items()},
        })
    return summaries


def _export(output_dir, split, provider, report):
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{split}-{provider}"
    json_path = output_dir / f"{stem}.json"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    fields = (
        "case_id", "suite", "cohort", "category", "query", "passed", "checks", "metrics", "observed",
        "retrieval_ms", "answer_ms", "workflow_ms", "mcp_ms", "case_ms", "retries", "token_usage", "error",
    )
    with (output_dir / f"{stem}.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for row in report["results"]:
            writer.writerow({key: json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list))
                             else value for key, value in row.items()})
    with (output_dir / f"{stem}-aggregate.csv").open("w", encoding="utf-8", newline="") as file:
        fields = ("suite", "cohort", "count", "passed", "runner_errors", "tool_errors", "provider_errors", "retries",
                  "token_totals", "metrics", "checks", "latency")
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for row in report["aggregate"]:
            writer.writerow({key: json.dumps(value, ensure_ascii=False) if isinstance(value, dict)
                             else value for key, value in row.items()})
    return json_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "holdout"), required=True)
    parser.add_argument("--provider", choices=("mock", "groq"), default="mock")
    parser.add_argument("--index-dir", type=Path, default=ROOT / ".rag_index" / "phase5")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "reports" / "phase5")
    args = parser.parse_args()
    if args.provider == "groq" and not os.environ.get("GROQ_API_KEY"):
        parser.error("GROQ_API_KEY is required for a live run.")
    dataset = ROOT / "benchmarks" / "phase5" / f"{args.split}.json"
    cases = load_cases(dataset, args.split)
    with patch.dict(os.environ, {**CONFIG, "LLM_PROVIDER": args.provider, "LOCAL_MODE": "true"}):
        rows, chunks = evaluate(cases, args.provider, args.index_dir.resolve())
    corpus = sorted({chunk.source for chunk in chunks})
    report = {
        "schema_version": 1, "split": args.split, "provider": args.provider,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "dataset": {"path": dataset.relative_to(ROOT).as_posix(), "cases": len(cases),
                    "sha256": hashlib.sha256(dataset.read_bytes()).hexdigest()},
        "configuration": {
            "corpus": "data", "documents": len(corpus), "chunks": len(chunks),
            "corpus_file_sha256": {
                source: hashlib.sha256((ROOT / "data" / source).read_bytes()).hexdigest() for source in corpus
            },
            "retrieval_candidates": CANDIDATE_CHUNKS, "answer_chunks": 3,
            "llm": GROQ_MODEL if args.provider == "groq" else "deterministic lexical extractive mock",
            "settings": CONFIG,
            "versions": {name: version(name) for name in ("mcp", "langgraph", "sentence-transformers", "faiss-cpu")},
        },
        "methodology": {
            "retrieval": "Fixed 50-chunk pool ranked by first distinct source. Gating filters each chunk before deduplication. Precision divides by 5; MRR is truncated at 5. Retrieval quality excludes OOD rows.",
            "answers": "Automated proxies using exact labelled evidence units and chunk-level citation support. Correctness requires at least one matched fact and supported emitted claims. Completeness is matched label coverage.",
            "workflow": "Scripted fixtures test execution and boundaries. Provider cohorts exercise actual planning, conditional selection and an independent intent prompt. Tool arguments and SQLite effects are inspected.",
            "transport": "Ticket and health tools use real MCP stdio. Workflow knowledge calls reuse the hybrid answer agent in-process to avoid model reload time.",
            "latency": "Wall-clock milliseconds. Retrieval uses one warmup per mode. Workflow totals measured run/resume calls; MCP timings include subprocess startup except for the shared unapproved-protocol probe, which times calls after initialization. p95 uses nearest rank and requires 20 samples.",
            "human_review": None, "llm_as_judge": None,
        },
        "limitations": [
            "Fictional corpus and authored labels; generalization and paraphrase entailment are unmeasured.",
            "Scripted plans are supplied fixtures rather than evidence of model planning accuracy.",
            "Token totals are provider-reported where available; SDK-internal retries are not visible.",
            "Security probes exercise enumerated local workflows and do not establish general adversarial safety.",
        ],
        "aggregate": _aggregate(rows),
        "failed_cases": [
            {"case_id": row["case_id"], "suite": row["suite"], "cohort": row["cohort"],
             "failed_checks": [name for name, value in row["checks"].items() if value is False]}
            for row in rows if not row["passed"]
        ],
        "results": rows,
    }
    print(f"Report: {_export(args.output_dir.resolve(), args.split, args.provider, report)}", flush=True)


if __name__ == "__main__":
    main()
