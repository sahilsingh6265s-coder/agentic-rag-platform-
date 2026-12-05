"""Regression coverage for the real stdio transport and durable ticket operations."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

import anyio
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "agents"))
import langgraph_workflow
import mcp_tool_client
from mcp_tool_client import SERVER_SCRIPT, execute_mcp_tool
from ticket_store import TicketStore
from workflow_tools import execute_tool


CREATE = {"issue_type": "vpn_failure", "description": "VPN fails after login", "priority": "Medium"}


def test_sdk_discovers_all_tools_and_denies_unapproved_write(tmp_path):
    async def inspect():
        server = StdioServerParameters(
            command=sys.executable,
            args=["-B", str(SERVER_SCRIPT)],
            env={"TICKET_DB_PATH": str(tmp_path / "tickets.sqlite")},
        )
        with anyio.fail_after(15):
            async with stdio_client(server) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    page = await session.list_tools()
                    tools = {tool.name: tool for tool in page.tools}
                    assert set(tools) == {
                        "create_ticket", "ticket_status", "list_tickets", "update_ticket",
                        "escalate_ticket", "system_health", "knowledge_retrieval", "ticket_analytics",
                    }
                    assert set(tools["create_ticket"].input_schema["required"]) == set(CREATE)
                    assert "approved" not in tools["create_ticket"].input_schema["properties"]
                    assert all(tool.output_schema for tool in tools.values())
                    assert (await session.call_tool("create_ticket", CREATE)).is_error
                    assert (await session.call_tool("system_health", {"system_name": "VPN"})).structured_content == {
                        "system": "VPN", "status": "Healthy",
                    }

    anyio.run(inspect)
    assert not (tmp_path / "tickets.sqlite").exists()


def test_sqlite_serializes_concurrent_retries_and_rejects_conflicting_replays(tmp_path):
    db = tmp_path / "tickets.sqlite"

    def create(_):
        return TicketStore(db).mutate("create_ticket", "employee-a", CREATE, "same-operation")

    with ThreadPoolExecutor(max_workers=6) as executor:
        outcomes = list(executor.map(create, range(12)))
    assert all(result == outcomes[0] for result in outcomes)
    ticket_id = outcomes[0]["ticket_id"]
    reopened = TicketStore(db)
    assert reopened.analytics("employee-a")["total"] == 1
    assert len(reopened.get("employee-a", ticket_id)["audit_history"]) == 1
    assert reopened.get("employee-b", ticket_id) == {"error": "Ticket not found"}
    with pytest.raises(ValueError, match="different operation"):
        reopened.mutate("create_ticket", "employee-a", {**CREATE, "priority": "High"}, "same-operation")


def test_real_mcp_ticket_lifecycle_and_shared_direct_baseline(monkeypatch, tmp_path):
    monkeypatch.setenv("TICKET_DB_PATH", str(tmp_path / "tickets.sqlite"))
    owner = "employee-a"
    created = execute_mcp_tool("create_ticket", CREATE, session_id=owner, approved=True, idempotency_key="create")
    ticket_id = created["ticket_id"]
    assert execute_mcp_tool(
        "create_ticket", CREATE, session_id=owner, approved=True, idempotency_key="create"
    ) == created
    assert execute_mcp_tool(
        "ticket_status", {"ticket_id": ticket_id}, session_id="employee-b"
    ) == {"error": "Ticket not found"}
    assert execute_mcp_tool(
        "escalate_ticket", {"ticket_id": ticket_id, "reason": "Many staff affected"},
        session_id=owner, approved=True, idempotency_key="escalate",
    )["status"] == "Escalated"
    resolved = execute_mcp_tool(
        "update_ticket", {
            "ticket_id": ticket_id, "status": "Resolved", "resolution_details": "Replaced VPN profile",
        },
        session_id=owner, approved=True, idempotency_key="resolve",
    )
    history = execute_tool("ticket_status", {"ticket_id": ticket_id}, session_id=owner)["audit_history"]
    assert [event["event"] for event in history] == ["create_ticket", "escalate_ticket", "update_ticket"]
    assert history[1]["details"]["reason"] == "Many staff affected"
    assert resolved["created_at"] == created["created_at"]
    assert resolved["updated_at"] > created["updated_at"]
    assert resolved["resolution_details"] == "Replaced VPN profile"
    assert execute_mcp_tool("list_tickets", {"status": "Resolved"}, session_id=owner)["tickets"] == [resolved]
    analytics = execute_mcp_tool("ticket_analytics", {}, session_id=owner)
    assert analytics["total"] == analytics["by_status"]["Resolved"] == analytics["by_priority"]["High"] == 1


def test_mcp_timeout_is_reported(monkeypatch, tmp_path):
    script = tmp_path / "unresponsive_server.py"
    script.write_text("import time\ntime.sleep(60)\n", encoding="utf-8")
    monkeypatch.setattr(mcp_tool_client, "SERVER_SCRIPT", script)
    monkeypatch.setenv("MCP_TIMEOUT_SECONDS", "0.2")
    with pytest.raises(RuntimeError, match="timed out"):
        execute_mcp_tool("system_health", {"system_name": "VPN"})


def test_mcp_knowledge_uses_configured_retrieval_and_returns_citations(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("RETRIEVAL_MODE", "tfidf")
    monkeypatch.setenv("RAG_MIN_RELEVANCE_SCORE", "0.05")
    answer = execute_mcp_tool(
        "knowledge_retrieval", {"query": "How often must I reset my password?"}
    )
    assert "password_policy.md" in answer["sources"]
    assert "[password_policy.md#chunk-" in answer["answer"]


def test_graph_resumes_approval_after_restart_and_dispatches_real_mcp(monkeypatch, tmp_path):
    monkeypatch.setenv("TICKET_DB_PATH", str(tmp_path / "tickets.sqlite"))
    checkpoint = str(tmp_path / "checkpoints.sqlite")
    plan = {
        "tasks": [{"node": "action", "tool": "create_ticket", "arguments": CREATE, "condition": "always"}],
        "clarification_question": None,
    }
    monkeypatch.setattr(langgraph_workflow, "call_llm", lambda *args, **kwargs: json.dumps(plan))

    workflow = langgraph_workflow.LangGraphWorkflow(checkpoint_path=checkpoint, tool_transport="mcp")
    try:
        pending = workflow.run("Open a VPN ticket", session_id="owner")
        assert pending["needs_confirmation"]
        assert TicketStore().analytics("owner")["total"] == 0
    finally:
        workflow.close()

    restarted = langgraph_workflow.LangGraphWorkflow(checkpoint_path=checkpoint, tool_transport="mcp")
    try:
        assert restarted.resume_pending("owner")["pending_action"] == pending["pending_action"]
        result = restarted.run(None, session_id="owner", confirmation=True)
        assert "Created ticket TCK-" in result["answer"]
        assert restarted.resume_pending("owner") is None
        assert TicketStore().analytics("owner")["total"] == 1
        assert restarted.resume_pending("someone-else") is None
    finally:
        restarted.close()


def test_graph_replay_after_ticket_commit_does_not_create_another_ticket(monkeypatch, tmp_path):
    monkeypatch.setenv("TICKET_DB_PATH", str(tmp_path / "tickets.sqlite"))
    checkpoint = str(tmp_path / "checkpoints.sqlite")
    plan = {
        "tasks": [{"node": "action", "tool": "create_ticket", "arguments": CREATE, "condition": "always"}],
        "clarification_question": None,
    }
    monkeypatch.setattr(langgraph_workflow, "call_llm", lambda *args, **kwargs: json.dumps(plan))

    def interrupted_after_commit(*args, **kwargs):
        execute_tool(*args, **kwargs)
        raise KeyboardInterrupt

    workflow = langgraph_workflow.LangGraphWorkflow(checkpoint_path=checkpoint, tool_transport="direct")
    try:
        assert workflow.run("Create a ticket", session_id="owner")["needs_confirmation"]
        with monkeypatch.context() as patch:
            patch.setattr(langgraph_workflow, "execute_direct_tool", interrupted_after_commit)
            with pytest.raises(KeyboardInterrupt):
                workflow.run(None, session_id="owner", confirmation=True)
    finally:
        workflow.close()

    restarted = langgraph_workflow.LangGraphWorkflow(checkpoint_path=checkpoint, tool_transport="direct")
    try:
        result = restarted.resume_pending("owner")
        assert result is not None
        if result.get("needs_confirmation"):
            result = restarted.run(None, session_id="owner", confirmation=True)
        tickets = TicketStore().list("owner", None, 20, 0)["tickets"]
        assert len(tickets) == 1
        assert tickets[0]["ticket_id"] in result["answer"]
        assert len(TicketStore().get("owner", tickets[0]["ticket_id"])["audit_history"]) == 1
    finally:
        restarted.close()
