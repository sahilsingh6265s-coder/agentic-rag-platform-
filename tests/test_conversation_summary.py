"""Regression tests for summaries backed by session checkpoints and ticket audit records."""

import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "agents"))
import langgraph_workflow as workflow_module
from ticket_store import TicketStore


SUMMARY_QUERY = "Summarize the issues I reported, which ticket was created, and which request I cancelled."


def _plan(*tasks, question=None):
    return json.dumps({"tasks": list(tasks), "clarification_question": question})


def _create(description):
    return {
        "node": "action",
        "tool": "create_ticket",
        "arguments": {"issue_type": "support_request", "description": description, "priority": "Medium"},
        "condition": "always",
    }


def test_summary_has_a_strict_standalone_schema():
    validate = workflow_module._validate_plan
    summary = {"node": "conversation_summary"}
    assert validate(_plan(summary), max_steps=8)["tasks"] == [summary]
    for task in (
        {**summary, "arguments": {}},
        {**summary, "tool": "ticket_status"},
        {"node": "diagnostic", "tool": "ticket_analytics", "arguments": {}, "condition": "always"},
    ):
        with pytest.raises(workflow_module.PlanValidationError) as error:
            validate(_plan(task), max_steps=8)
        assert error.value.code == "task_fields"
    with pytest.raises(workflow_module.PlanValidationError, match="must stand alone"):
        validate(_plan(summary, _create("New issue")), max_steps=8)


def test_exact_query_summarizes_empty_session_without_llm_or_tool_calls(monkeypatch, tmp_path):
    def unexpected(*args, **kwargs):
        pytest.fail("The summary should read local records without invoking the LLM or a tool.")

    monkeypatch.setenv("TICKET_DB_PATH", str(tmp_path / "tickets.sqlite"))
    for name in ("call_llm", "execute_tool", "execute_direct_tool"):
        monkeypatch.setattr(workflow_module, name, unexpected)
    workflow = workflow_module.LangGraphWorkflow(checkpoint_path=":memory:")
    try:
        result = workflow.run(SUMMARY_QUERY, session_id="empty")
        assert "No prior requests recorded." in result["answer"]
        assert "No tickets recorded for this session." in result["answer"]
        assert "No declined approvals found" in result["answer"]
        assert result["tool_calls"] == []
        assert result["trace"][-1]["agent"] == "ConversationSummary"
        assert not (tmp_path / "tickets.sqlite").exists()
    finally:
        workflow.close()


def test_summary_after_restart_uses_all_completed_runs_and_owned_ticket_records(monkeypatch, tmp_path):
    monkeypatch.setenv("TICKET_DB_PATH", str(tmp_path / "tickets.sqlite"))
    plans = {
        "My VPN disconnects": _plan(_create("VPN disconnects")),
        "My laptop screen flickers": _plan(_create("Laptop screen flickers"), _create("Mouse replacement")),
        "I can't access email": _plan(_create("Cannot access email")),
        "Other employee's issue": _plan(_create("Private network issue")),
    }
    monkeypatch.setattr(
        workflow_module,
        "call_llm",
        lambda prompt, system: plans.get(
            json.loads(prompt)["current_user_request"],
            _plan(question="Could you provide more information?"),
        ),
    )
    checkpoint_path = str(tmp_path / "checkpoints.sqlite")
    owner = "summary-owner"
    workflow = workflow_module.LangGraphWorkflow(checkpoint_path=checkpoint_path, tool_transport="direct")
    try:
        assert workflow.run("My VPN disconnects", session_id=owner)["needs_confirmation"]
        workflow.run(None, session_id=owner, confirmation=True)
        assert workflow.run("My laptop screen flickers", session_id=owner)["needs_confirmation"]
        assert workflow.run(None, session_id=owner, confirmation=True)["needs_confirmation"]
        workflow.run(None, session_id=owner, confirmation=False)
        assert workflow.run("I can't access email", session_id=owner)["needs_confirmation"]
        workflow.run(None, session_id=owner, confirmation=False)
        assert workflow.run("Other employee's issue", session_id="other")["needs_confirmation"]
        workflow.run(None, session_id="other", confirmation=True)
        # The early approvals and report no longer fit in the planner's rolling transcript.
        for number in range(10):
            workflow.run(f"Unrelated follow-up {number}", session_id=owner)
        active = workflow.graph.get_state(workflow._session_config(owner)).values
        assert all(message["content"] != "My VPN disconnects" for message in active["conversation"])
    finally:
        workflow.close()

    store = TicketStore()
    tickets = {ticket["description"]: ticket["ticket_id"] for ticket in store.list(owner, None, 20, 0)["tickets"]}
    other_id = store.list("other", None, 20, 0)["tickets"][0]["ticket_id"]
    store.mutate(
        "update_ticket", owner,
        {"ticket_id": tickets["VPN disconnects"], "description": "Changed wording", "status": "Resolved"},
        "approved-update",
    )
    restarted = workflow_module.LangGraphWorkflow(checkpoint_path=checkpoint_path)
    try:
        answer = restarted.run(SUMMARY_QUERY, session_id=owner)["answer"]
        reports, created, cancelled = answer.split("\n\n")
        assert "My VPN disconnects" in reports
        assert "I can't access email" in reports
        assert f"{tickets['VPN disconnects']} — VPN disconnects (current status: Resolved)" in created
        assert f"{tickets['Laptop screen flickers']} — Laptop screen flickers" in created
        assert "Changed wording" not in created
        assert "Mouse replacement" in cancelled
        assert "Cannot access email" in cancelled
        assert "TCK-" not in cancelled
        assert other_id not in answer
        assert "Private network issue" not in answer
        assert "Other employee's issue" not in answer
        assert restarted.run(SUMMARY_QUERY, session_id=owner)["answer"] == answer
    finally:
        restarted.close()


def test_supervisor_can_select_summary_from_other_phrasings(monkeypatch, tmp_path):
    monkeypatch.setenv("TICKET_DB_PATH", str(tmp_path / "tickets.sqlite"))
    monkeypatch.setattr(
        workflow_module, "call_llm", lambda *args, **kwargs: _plan({"node": "conversation_summary"})
    )
    workflow = workflow_module.LangGraphWorkflow(checkpoint_path=":memory:")
    try:
        result = workflow.run("Could you bring me up to speed on the support history?")
        assert result["trace"][-1]["tool_outcome"] == "summarized"
        assert result["tool_calls"] == []
    finally:
        workflow.close()


def test_summary_handler_preserves_pending_approval(monkeypatch, tmp_path):
    monkeypatch.setenv("TICKET_DB_PATH", str(tmp_path / "tickets.sqlite"))
    monkeypatch.setattr(workflow_module, "call_llm", lambda *args, **kwargs: _plan(_create("VPN issue")))
    workflow = workflow_module.LangGraphWorkflow(checkpoint_path=":memory:")
    try:
        assert workflow.run("File a ticket for my VPN")["needs_confirmation"]
        with pytest.raises(ValueError, match="paused for action confirmation"):
            workflow.run(SUMMARY_QUERY)
        workflow.run(None, confirmation=False)
        result = workflow.run(SUMMARY_QUERY)
        assert "No tickets recorded for this session." in result["answer"]
        assert "Create ticket: VPN issue" in result["answer"]
    finally:
        workflow.close()
