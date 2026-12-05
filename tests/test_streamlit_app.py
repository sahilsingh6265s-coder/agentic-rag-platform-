"""Phase 6 browser-triggered behavior and local service boundaries."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import sys

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.application import service as service_module
from src.application.reports import ReportRepository, ReportUnavailable
from src.application.service import ApplicationService, TicketStore, WorkspaceError

APP = ROOT / "streamlit_app.py"
PAGES = "src/application/pages"


@pytest.fixture
def workspace_env(monkeypatch, tmp_path):
    monkeypatch.setenv("WEB_WORKSPACE_DB", str(tmp_path / "workspaces.sqlite"))
    monkeypatch.setenv("LANGGRAPH_CHECKPOINT_PATH", str(tmp_path / "checkpoints.sqlite"))
    monkeypatch.setenv("TICKET_DB_PATH", str(tmp_path / "tickets.sqlite"))
    monkeypatch.setenv("WEB_REPORTS_DIR", str(ROOT / "reports"))
    monkeypatch.setenv("WEB_DEFAULT_RETRIEVAL_MODE", "tfidf")
    monkeypatch.setenv("WEB_DEFAULT_PROVIDER", "mock")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    return tmp_path


def _app():
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    assert not app.exception
    return app


def _page(app, name):
    app.switch_page(f"{PAGES}/{name}.py").run()
    assert not app.exception
    return app


def _by_label(elements, label):
    return next(element for element in elements if element.label == label)


def _ticket_request():
    return {"description": "VPN keeps disconnecting", "issue_type": "vpn", "priority": "Medium"}


def test_app_startup_empty_operations_and_real_evaluation_reports(workspace_env):
    app = _app()
    assert app.chat_input
    _page(app, "operations")
    assert {metric.label: metric.value for metric in app.metric} == {
        "Total": "0", "Open": "0", "Resolved": "0", "Escalated": "0",
    }
    assert any("No tickets" in element.value for element in app.info)
    _page(app, "evaluation")
    assert {metric.label: metric.value for metric in app.metric}["Labeled cases"] == "87"
    assert app.get("plotly_chart")
    _by_label(app.selectbox, "Dataset").set_value("development").run()
    assert not app.exception
    assert any("Development" in item.value for item in app.caption)


def test_chat_uses_real_mcp_retrieval_and_restores_supporting_excerpt(workspace_env):
    app = _app()
    app.chat_input[0].set_value("How often must I reset my password?").run()
    assert not app.exception
    assert any("90 days" in element.value for element in app.text)
    assert any("Supporting sources" in element.label for element in app.expander)
    assert any("Execution trace" in element.label for element in app.expander)
    refreshed = _app()
    assert any("90 days" in element.value for element in refreshed.text)
    assert any("password_policy.md#chunk-" in element.value for element in refreshed.text)


def test_review_buttons_and_pending_recovery_across_browser_sessions(workspace_env):
    app = _page(_app(), "operations")
    _by_label(app.text_area, "Issue description").set_value("My VPN drops after login")
    _by_label(app.button, "Request ticket").click().run()
    assert not app.exception
    service = ApplicationService()
    session = service.workspaces()[0]["session_id"]
    assert service.operations(session)["records"] == []

    reloaded = _app()
    assert _by_label(reloaded.button, "Approve")
    assert _by_label(reloaded.button, "Reject")
    assert _by_label(reloaded.button, "Save configuration").disabled
    _by_label(reloaded.button, "Approve").click().run()
    assert not reloaded.exception
    assert any("Created ticket" in element.value for element in reloaded.text)
    assert len(service.operations(session)["records"]) == 1

    service.request_ticket_action(session, "create_ticket", _ticket_request())
    reloaded = _app()
    _by_label(reloaded.button, "Reject").click().run()
    assert not reloaded.exception
    assert any("approval was declined" in element.value for element in reloaded.text)
    assert len(service.operations(session)["records"]) == 1


def test_duplicate_approval_is_serialized_and_updates_and_escalations_require_approval(workspace_env):
    service = ApplicationService()
    session = service.workspaces()[0]["session_id"]
    service.request_ticket_action(session, "create_ticket", _ticket_request())
    pending = service.chat(session)["pending"]

    def approve():
        try:
            return ApplicationService().decide(session, pending["action_id"], True)["answer"]
        except WorkspaceError:
            return "stale"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(lambda _: approve(), range(2)))
    assert outcomes.count("stale") == 1
    created = service.operations(session)["records"]
    assert len(created) == 1
    ticket = created[0]["ticket_id"]

    service.request_ticket_action(session, "update_ticket", {"ticket_id": ticket, "status": "In Progress"})
    pending = service.chat(session)["pending"]
    assert service.ticket(session, ticket)["status"] == "Open"
    service.decide(session, pending["action_id"], True)
    assert service.ticket(session, ticket)["status"] == "In Progress"

    service.request_ticket_action(session, "escalate_ticket", {"ticket_id": ticket, "reason": "Repeated outage"})
    pending = service.chat(session)["pending"]
    assert service.ticket(session, ticket)["priority"] == "Medium"
    service.decide(session, pending["action_id"], True)
    detail = service.ticket(session, ticket)
    assert detail["status"] == "Escalated"
    assert detail["priority"] == "High"
    assert [entry["event"] for entry in detail["audit_history"]] == [
        "create_ticket", "update_ticket", "escalate_ticket",
    ]


def test_scope_real_dashboard_aggregation_and_authorized_csv(workspace_env):
    service = ApplicationService()
    first = service.workspaces()[0]["session_id"]
    second = service.create_workspace("Another workstream")
    store = TicketStore()
    visible = store.mutate("create_ticket", first, {**_ticket_request(), "description": "=1+1"}, "visible")
    other = store.mutate("create_ticket", second, _ticket_request(), "private")
    cli = store.mutate("create_ticket", "default", _ticket_request(), "cli")
    dashboard = service.operations(first)
    assert dashboard["status"] == {"Open": 1}
    assert dashboard["priority"] == {"Medium": 1}
    assert sum(dashboard["created_by_day"].values()) == 1
    assert dashboard["categories"] == {"vpn": 1}
    assert service.ticket(first, other["ticket_id"]) == {"error": "Ticket not found"}
    with pytest.raises(WorkspaceError, match="existing local workspace"):
        service.operations("default")
    with pytest.raises(WorkspaceError, match="Ticket not found"):
        service.request_ticket_action(first, "update_ticket", {"ticket_id": other["ticket_id"], "status": "Closed"})
    export = service.export_tickets(first, [visible["ticket_id"], other["ticket_id"], cli["ticket_id"]])
    assert visible["ticket_id"] in export and "'=1+1" in export
    assert other["ticket_id"] not in export and cli["ticket_id"] not in export


def test_operations_filters_render_real_ticket_and_audit(workspace_env):
    service = ApplicationService()
    session = service.workspaces()[0]["session_id"]
    store = TicketStore()
    match = store.mutate("create_ticket", session, _ticket_request(), "vpn")
    store.mutate("create_ticket", session, {**_ticket_request(), "description": "Laptop battery"}, "laptop")
    app = _page(_app(), "operations")
    assert next(metric.value for metric in app.metric if metric.label == "Total") == "2"
    _by_label(app.text_input, "Search tickets").set_value("disconnecting").run()
    assert not app.exception
    _by_label(app.selectbox, "Open a ticket").set_value(match["ticket_id"]).run()
    assert not app.exception
    assert any("Audit history" in item.label for item in app.expander)
    assert any("VPN keeps disconnecting" in item.value for item in app.text)
    _by_label(app.text_input, "Search tickets").set_value("not in any record").run()
    assert not app.exception
    assert any("No tickets match" in item.value for item in app.info)


def test_per_workspace_provider_configuration_and_settings_lock(workspace_env, monkeypatch):
    service = ApplicationService()
    first = service.workspaces()[0]["session_id"]
    second = service.create_workspace("Sandbox")
    with pytest.raises(WorkspaceError, match="GROQ_API_KEY"):
        service.configure(first, "groq", "semantic")
    monkeypatch.setenv("GROQ_API_KEY", "test-only-not-presented-to-browser")
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("RETRIEVAL_MODE", "hybrid")
    service.configure(first, "groq", "semantic")
    calls = []

    def planner(prompt, system, *, provider):
        calls.append(provider)
        return '{"tasks":[{"node":"knowledge","tool":"knowledge_retrieval","arguments":{"query":"test"}}],"clarification_question":null}'

    def tool(name, arguments, *, knowledge_settings, **kwargs):
        calls.append(knowledge_settings)
        return {"answer": "Scoped settings", "sources": [], "citations": []}

    monkeypatch.setattr(service_module, "call_llm", planner)
    monkeypatch.setattr(service_module, "execute_mcp_tool", tool)
    service.send(first, "A request")
    service.send(second, "Another request")
    assert calls == [
        "groq", {"LLM_PROVIDER": "groq", "RETRIEVAL_MODE": "semantic"},
        "mock", {"LLM_PROVIDER": "mock", "RETRIEVAL_MODE": "tfidf"},
    ]
    assert os.environ["LLM_PROVIDER"] == "mock"
    assert os.environ["RETRIEVAL_MODE"] == "hybrid"
    service.request_ticket_action(first, "create_ticket", _ticket_request())
    with pytest.raises(WorkspaceError, match="Finish the current request"):
        service.configure(first, "mock", "hybrid")


def test_evaluation_data_and_missing_provider_state(workspace_env, monkeypatch):
    repository = ReportRepository()
    loaded = repository.load("holdout", "mock")
    assert len(loaded.cases) == len(loaded.data["results"]) == 520
    assert len(loaded.downloads) == 3
    assert repository.historical()[0] == 60
    with pytest.raises(ReportUnavailable, match="not measured"):
        repository.load("holdout", "groq")
    monkeypatch.setenv("WEB_REPORTS_DIR", str(workspace_env / "no-reports"))
    app = _page(_app(), "evaluation")
    assert any("not measured" in element.value for element in app.warning)


def test_app_refuses_non_loopback_browser_context(workspace_env):
    app = AppTest.from_file(str(APP))
    app.context["url"] = "https://external.example/"
    app.run()
    assert not app.exception
    assert any("only on loopback" in item.value for item in app.error)
    assert not (workspace_env / "workspaces.sqlite").exists()
