from pathlib import Path
from threading import Event
from time import monotonic, sleep

from fastapi.testclient import TestClient
import pytest

from src.application.api import MAX_BODY, create_app
from src.application.demo_sessions import DemoSessions, DemoSettings


KEY = "test-gateway-secret-for-demo-api-only"
GATEWAY = {"x-demo-proxy-key": KEY, "x-demo-client-ip": "192.0.2.10"}
QUERY = "What are the company password requirements?"


def settings(path, **changes):
    return DemoSettings(KEY, path, retrieval_mode="tfidf", **changes)


def create_visitor(client):
    result = client.post("/v1/sessions", headers=GATEWAY)
    assert result.status_code == 201, result.text
    assert result.json()["provider"] == "mock"
    return {**GATEWAY, "Authorization": f"Bearer {result.json()['token']}"}


@pytest.fixture
def demo(tmp_path, monkeypatch):
    private = tmp_path / "original-tickets.sqlite"
    monkeypatch.setenv("TICKET_DB_PATH", str(private))
    monkeypatch.setenv("LANGGRAPH_CHECKPOINT_PATH", str(tmp_path / "original-checkpoints.sqlite"))
    with TestClient(create_app(settings(tmp_path / "state"))) as client:
        yield client
    assert not list(tmp_path.glob("original-*.sqlite"))


def test_demo_chat_retrieves_cites_and_isolates_history(demo):
    a, b = create_visitor(demo), create_visitor(demo)
    assert demo.get("/health/live").json() == {"status": "ok"}
    assert demo.get("/health/ready").json() == {"status": "ready"}
    assert demo.get("/v1/conversation").json()["code"] == "unauthorized"
    assert demo.get("/v1/conversation", headers=GATEWAY).json()["code"] == "session_required"
    assert demo.get("/v1/session", headers={**a, "Authorization": "Bearer " + "a" * 43}).status_code == 401
    result = demo.post("/v1/chat", headers=a, json={"query": QUERY, "retrieval_mode": "tfidf"})
    assert result.status_code == 200, result.text
    history = result.json()
    turn, = history["turns"]
    assert turn["query"] == QUERY and turn["answer"] and turn["citations"]
    assert any("knowledge_retrieval" in node["selected_tools"] for node in turn["trace"])
    assert demo.get("/v1/conversation", headers=a).json() == history
    assert demo.get("/v1/conversation", headers=b).json()["turns"] == []
    assert result.headers["Cache-Control"] == "no-store"


def test_ticket_approval_and_history_survive_restart_without_cross_visitor_access(tmp_path):
    configure = settings(tmp_path)
    description = "Replace the fictional warehouse router"
    with TestClient(create_app(configure)) as client:
        a, b = create_visitor(client), create_visitor(client)
        original = client.get("/v1/tickets", headers=a).json()
        foreign = original["records"][0]["ticket_id"]
        assert client.get(f"/v1/tickets/{foreign}", headers=b).status_code == 404
        payload = {"ticket_id": foreign, "priority": "High"}
        assert client.post("/v1/ticket-operations/update", headers=b, json=payload).status_code == 404
        request = client.post("/v1/ticket-operations/create", headers=a,
                              json={"issue_type": "hardware", "description": description, "priority": "Low"})
        assert request.status_code == 202, request.text
        approval = request.json()["pending"]
        assert client.get("/v1/approvals/pending", headers=b).json()["pending"] is None
        assert client.get("/v1/tickets", headers=a).json()["total"] == 3

    with TestClient(create_app(configure)) as client:
        assert client.get("/v1/approvals/pending", headers=a).json()["pending"] == approval
        assert client.post("/v1/conversation/recover", headers=a).json()["pending"] == approval
        endpoint = f"/v1/approvals/{approval['action_id']}"
        assert client.post(endpoint, headers=b, json={"approved": True}).status_code == 409
        result = client.post(endpoint, headers=a, json={"approved": True})
        assert result.status_code == 200, result.text
        assert result.json()["pending"] is None
        assert client.post(endpoint, headers=a, json={"approved": True}).status_code == 409
        filtered = client.get("/v1/tickets", headers=a, params={"search": description}).json()
        assert filtered["matched"] == 1 and filtered["total"] == 4
        ticket, = filtered["records"]
        details = client.get(f"/v1/tickets/{ticket['ticket_id']}", headers=a).json()
        assert [event["event"] for event in details["audit_history"]] == ["create_ticket"]
        assert "session_id" not in details["audit_history"][0]["details"]["after"]
        assert client.get("/v1/tickets", headers=b).json()["total"] == 3
        assert client.get("/v1/conversation", headers=b).json()["turns"] == []


def test_rejection_and_simulated_health(demo):
    a = create_visitor(demo)
    ticket, *_ = demo.get("/v1/tickets", headers=a).json()["records"]
    result = demo.post("/v1/ticket-operations/escalate", headers=a,
                       json={"ticket_id": ticket["ticket_id"], "reason": "Fictional urgent request"})
    approval = result.json()["pending"]
    endpoint = f"/v1/approvals/{approval['action_id']}"
    assert demo.post(endpoint, headers=a, json={"approved": "false"}).status_code == 422
    assert demo.post(endpoint, headers=a, json={"approved": False}).status_code == 200
    assert demo.get(f"/v1/tickets/{ticket['ticket_id']}", headers=a).json()["status"] == ticket["status"]
    health = demo.get("/v1/service-health", headers=a).json()
    assert health["simulated"] and {row["system"] for row in health["services"]} == {
        "Asset Management System", "Email", "HR Portal", "VPN"
    }


def test_evaluation_reads_versioned_artifacts(demo):
    for split in ("holdout", "development"):
        route = f"/v1/evaluations/{split}/mock"
        response = demo.get(route, headers=GATEWAY)
        assert response.status_code == 200, response.text
        assert response.json()["dataset"]["cases"] == 87
        assert response.json()["cases"][0]["case_id"]
        for suffix, extension in (("json", "json"), ("csv", "csv"), ("aggregate", "csv")):
            download = demo.get(f"{route}/{suffix}", headers=GATEWAY)
            assert download.status_code == 200 and download.headers["Content-Disposition"].endswith(f'.{extension}"')
    assert demo.get("/v1/evaluations/holdout/groq", headers=GATEWAY).json()["code"] == "report_unavailable"
    assert demo.get("/v1/evaluations/historical", headers=GATEWAY).json()["question_count"] == 60
    historic = demo.get("/v1/evaluations/historical/csv", headers=GATEWAY)
    assert historic.status_code == 200 and "retrieval_benchmark.csv" in historic.headers["Content-Disposition"]


def test_validation_sanitizes_and_bounds_inputs(demo):
    a = create_visitor(demo)
    route = "/v1/chat"
    large = demo.post(route, headers=a, content=b" " * (MAX_BODY + 1))
    assert large.status_code == 413
    invalid = demo.post(route, headers=a, json={"query": "secret" * 350, "retrieval_mode": "tfidf"})
    assert invalid.status_code == 422 and "secret" not in invalid.text
    invalid = demo.post(route, headers=a, json={"query": QUERY, "retrieval_mode": "tfidf", "session_id": "default"})
    assert invalid.status_code == 422
    assert demo.post("/v1/ticket-operations/update", headers=a, json={"ticket_id": "invalid"}).status_code == 422


def test_work_timeout_retains_lock_and_errors_are_sanitized(tmp_path, monkeypatch):
    with TestClient(create_app(settings(tmp_path, timeout_seconds=0.15)), raise_server_exceptions=False) as client:
        headers = create_visitor(client)
        release = Event()
        entered = Event()

        def slow(*args):
            entered.set()
            release.wait(3)
            raise RuntimeError("private provider details")

        service = client.app.state.sessions.service
        monkeypatch.setattr(service, "send", slow)
        try:
            body = {"query": QUERY, "retrieval_mode": "tfidf"}
            first = client.post("/v1/chat", headers=headers, json=body)
            assert first.status_code == 504 and entered.is_set()
            assert client.post("/v1/chat", headers=headers, json=body).status_code == 503
        finally:
            release.set()
        until = monotonic() + 2
        while not client.app.state.active.done() and monotonic() < until:
            sleep(0.01)
        failed = client.post("/v1/chat", headers=headers, json=body)
        assert failed.status_code == 500 and "private" not in failed.text


def test_rate_limit_persists_and_public_requires_mounted_volume(tmp_path):
    with pytest.raises(ValueError, match="persistent volume"):
        DemoSessions(settings(tmp_path, public=True))
    config = settings(tmp_path, daily_work_limit=1)
    with TestClient(create_app(config)) as client:
        headers = create_visitor(client)
        assert client.post("/v1/conversation/recover", headers=headers).is_success
    with TestClient(create_app(config)) as client:
        limited = client.post("/v1/conversation/recover", headers=headers)
        assert limited.status_code == 429 and int(limited.headers["Retry-After"]) > 0
