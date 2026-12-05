"""Deterministic Phase 5 metrics shared by the report runner and regression tests."""

import math
from statistics import median

from grounding import CITATION, evidence_units, normalize, verify_answer


def document_ranking(chunks, threshold=None, limit=5):
    ranked = dict.fromkeys(
        chunk.source for chunk in chunks if threshold is None or chunk.score >= threshold
    )
    return list(ranked)[:limit]


def retrieval_metrics(ranking, expected):
    expected = set(expected)
    ranking = list(dict.fromkeys(ranking))[:5]
    if not expected:
        return {"ood_rejected": float(not ranking)}
    return {
        **{f"recall_at_{k}": len(expected.intersection(ranking[:k])) / len(expected) for k in (1, 3, 5)},
        "precision_at_5": len(expected.intersection(ranking)) / 5,
        "mrr_at_5": next((1 / rank for rank, doc in enumerate(ranking, 1) if doc in expected), 0.0),
        "in_domain_rejected": float(not ranking),
    }


def answer_metrics(result, expected_facts, evidence):
    answer = "" if result["abstained"] else result["answer"]
    metadata = {citation["citation"] for citation in result["citations"]}
    emitted = CITATION.findall(answer)
    valid = [token for token in emitted if token in metadata and token in evidence]
    units = [unit for unit in evidence_units(answer) if CITATION.sub("", unit).strip()]
    independently_supported = []
    for unit in units:
        try:
            verified = verify_answer(unit, evidence, attribute_uncited=False)
        except RuntimeError:
            continue
        independently_supported.extend(verified["claims"])
    observed_facts = {normalize(claim["claim"]) for claim in independently_supported}
    expected = {normalize(fact) for fact in expected_facts}
    found = observed_facts & expected
    unsupported = len(units) - len(independently_supported)
    return {
        "answer_correctness_proxy": float(bool(found) and not unsupported) if expected else float(not units),
        "answer_completeness_proxy": len(found) / len(expected) if expected else None,
        "citation_validity": len(valid) / len(emitted) if emitted else None,
        "citation_support_proxy": len(independently_supported) / len(units) if units else None,
        "unsupported_claims_emitted": unsupported,
        "unsupported_claims_removed": result["grounding"]["unsupported_claims_removed"],
        "answered": float(bool(units)),
    }


def latency_summary(samples):
    if not samples:
        return {"count": 0, "median_ms": None, "p95_ms": None}
    # Nearest rank. Small groups expose the median and sample count only.
    ordered = sorted(samples)
    return {
        "count": len(ordered),
        "median_ms": median(ordered),
        "p95_ms": ordered[math.ceil(0.95 * len(ordered)) - 1] if len(ordered) >= 20 else None,
    }
