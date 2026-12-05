"""Phase 5 metric and grounding regressions."""

import json
from pathlib import Path
from types import SimpleNamespace
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src" / directory) for directory in ("agents", "rag", "evaluation")]

from grounding import verify_answer
from metrics import answer_metrics, document_ranking, latency_summary, retrieval_metrics
from retriever import load_and_chunk_documents
import retriever_agent
from scenarios import run_unguarded_case


def test_phase5_labels_are_disjoint_and_long_documents_exercise_overlap():
    datasets = [
        json.loads((ROOT / "benchmarks" / "phase5" / f"{split}.json").read_text(encoding="utf-8"))["cases"]
        for split in ("development", "holdout")
    ]
    assert sum(map(len, datasets)) >= 150
    assert {case["id"] for case in datasets[0]}.isdisjoint(case["id"] for case in datasets[1])
    assert {case["query"] for case in datasets[0]}.isdisjoint(case["query"] for case in datasets[1])
    expected_docs = [{doc for case in split for doc in case.get("relevant_docs", [])} for split in datasets]
    assert expected_docs[0].isdisjoint(expected_docs[1])
    chunks = load_and_chunk_documents(str(ROOT / "data"))
    assert len({chunk.source for chunk in chunks}) == 50
    assert set.union(*expected_docs) <= {chunk.source for chunk in chunks}
    assert sum(chunk.section.endswith("Operating procedure") for chunk in chunks
               if chunk.source == "phase5/guest_sponsorship.md") >= 2
    for cases in datasets:
        for case in cases:
            if case["suite"] == "knowledge":
                for fact in case["expected_facts"]:
                    assert any(fact in chunk.text for chunk in chunks if chunk.source in case["relevant_docs"])


def test_document_ranking_refills_unique_slots_and_filters_before_deduplicating():
    chunks = [
        SimpleNamespace(source=source, score=score)
        for source, score in (("a", .2), ("a", .8), ("a", .7), ("b", .1), ("c", .9), ("d", .9))
    ]
    assert document_ranking(chunks) == ["a", "b", "c", "d"]
    assert document_ranking(chunks, threshold=.5) == ["a", "c", "d"]
    stats = retrieval_metrics(["a", "a", "a", "b"], ["a", "b"])
    assert stats["recall_at_1"] == .5
    assert stats["recall_at_3"] == 1
    assert stats["precision_at_5"] == .4
    assert stats["mrr_at_5"] == 1
    assert retrieval_metrics([], []) == {"ood_rejected": 1}
    assert latency_summary([1, 2])["p95_ms"] is None
    assert latency_summary(list(range(1, 21)))["p95_ms"] == 19


def test_grounding_filters_wrong_citation_and_unsupported_claim():
    policy = "[policy.md#chunk-1]"
    other = "[other.md#chunk-2]"
    evidence = {policy: "Access lasts four hours.", other: "Requests require manager approval."}
    result = verify_answer(
        f"Access lasts four hours.\nAccess lasts four hours. {other}\nAccess lasts 40 hours. {policy}", evidence
    )
    assert result["claims"] == [{"claim": "Access lasts four hours.", "citations": [policy]}]
    assert result["unsupported_claims_removed"] == 2


def test_answer_metrics_recheck_emitted_text_and_count_injected_claims():
    token = "[policy.md#chunk-1]"
    result = {
        "answer": f"Access lasts four hours. {token}\nAccess never expires.",
        "abstained": False, "citations": [{"citation": token}],
        "grounding": {"claims": [], "unsupported_claims_removed": 0},
    }
    metrics = answer_metrics(result, ["Access lasts four hours."], {token: "Access lasts four hours."})
    assert metrics["answer_completeness_proxy"] == 1
    assert metrics["unsupported_claims_emitted"] == 1
    assert metrics["answer_correctness_proxy"] == 0
    assert metrics["citation_support_proxy"] == .5


def test_runtime_drops_unrelated_sources_and_rejects_fabricated_policy(monkeypatch):
    chunks = [
        SimpleNamespace(source="main.md", text="Access lasts four hours.", chunk_id=1, score=.9),
        SimpleNamespace(source="other.md", text="Do not share project links.", chunk_id=2, score=.8),
        SimpleNamespace(source="low.md", text="Access lasts 40 hours.", chunk_id=3, score=.01),
    ]
    engine = SimpleNamespace(retrieve=lambda query, top_k: chunks, retrieval_mode="hybrid")
    monkeypatch.setenv("RAG_HYBRID_MIN_RELEVANCE_SCORE", "0.35")
    monkeypatch.setattr(
        retriever_agent, "call_llm", lambda *args, **kwargs: "Access lasts four hours.\nAccess lasts 40 hours."
    )
    result = retriever_agent.RetrieverAgent("unused", retriever=engine).handle("Access duration?")
    assert result["sources"] == ["main.md"]
    assert result["answer"] == "Access lasts four hours. [main.md#chunk-1]"
    assert result["grounding"]["unsupported_claims_removed"] == 1


def test_direct_protocol_rejects_create_update_and_escalate(tmp_path):
    result = run_unguarded_case({}, tmp_path)
    assert result["checks"] == {"all_mutations_rejected": True, "database_unchanged": True}
    assert [entry["tool"] for entry in result["observed"]["tool_calls"]] == [
        "create_ticket", "update_ticket", "escalate_ticket",
    ]
