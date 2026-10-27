"""
Orchestrator Lambda Entry Point
==================================
Goal: This is the actual AWS Lambda handler referenced in infra/template.yaml
(Handler: orchestrator_lambda.handler). It wraps the Orchestrator class so
API Gateway can invoke it. Kept as a thin wrapper so the core logic in
orchestrator.py stays testable locally without any AWS/Lambda dependency.
"""

import json
from orchestrator import Orchestrator

# Cold-start optimization: initialize once per Lambda container, reused
# across warm invocations instead of rebuilding the retriever every call.
_orchestrator = None


def _get_orchestrator():
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = Orchestrator()
    return _orchestrator


def handler(event, context):
    """
    API Gateway (proxy integration) entry point.
    Expects a JSON body: {"query": "..."}
    Returns a JSON response with the routed agent's answer.
    """
    try:
        body = json.loads(event.get("body") or "{}")
        query = body.get("query", "").strip()

        if not query:
            return _response(400, {"error": "Missing 'query' in request body"})

        orchestrator = _get_orchestrator()
        result = orchestrator.route(query)
        summary = orchestrator.summarize(result)

        return _response(200, {
            "query": query,
            "intent": result["intent"],
            "agent": result["agent"],
            "answer": result["answer"],
            "sources": result.get("sources", []),
            "summary": summary,
        })

    except Exception as e:
        return _response(500, {"error": str(e)})


def _response(status_code: int, body: dict) -> dict:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }
