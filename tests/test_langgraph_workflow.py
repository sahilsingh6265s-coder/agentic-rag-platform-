import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "agents"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "mcp_servers"))

import action_agent
import langgraph_workflow as workflow_module
import orchestrator as baseline_module
import ticket_server
from langgraph_workflow import LangGraphWorkflow
from llm_client import _mock_llm
import workflow_tools
from workflow_tools import ToolValidationError, execute_tool


def _task(node, tool, arguments, condition=None):
    task = {"node": node, "tool": tool, "arguments": arguments}
    if node == "action":
        task["condition"] = condition
    return task


def _set_plan(monkeypatch, tasks, question=None, decision="create_ticket"):
    plan = {"tasks": tasks, "clarification_question": question}

    def fake_call(prompt, system):
        if system == workflow_module._DECISION_SYSTEM:
            return json.dumps(
                {
                    "decision": decision,
                    "clarification_question": (
                        "Which troubleshooting steps have you tried?"
                        if decision == "clarify"
                        else None
                    ),
                }
            )
        return json.dumps(plan)

    monkeypatch.setattr(
        workflow_module,
        "call_llm",
        fake_call,
    )


def test_supervisor_routes_to_knowledge_and_traces_citations(monkeypatch):
    _set_plan(
        monkeypatch,
        [
            _task(
                "knowledge",
                "knowledge_retrieval",
                {"query": "password expiry"},
            )
        ],
    )
    tool_calls = []

    def fake_execute(tool, arguments, **kwargs):
        tool_calls.append((tool, arguments))
        return {
            "answer": "Passwords expire every 90 days. [password_policy.md#chunk-1]",
            "sources": ["password_policy.md"],
            "citations": [{"citation": "[password_policy.md#chunk-1]"}],
        }

    monkeypatch.setattr(workflow_module, "execute_tool", fake_execute)
    workflow = LangGraphWorkflow(checkpoint_path=":memory:")
    try:
        result = workflow.run("How often do passwords expire?", session_id="knowledge")
    finally:
        workflow.close()

    assert tool_calls == [
        ("knowledge_retrieval", {"query": "password expiry"})
    ]
    assert result["sources"] == ["password_policy.md"]
    assert result["citations"] == ["[password_policy.md#chunk-1]"]
    assert [event["agent"] for event in result["trace"]] == [
        "SupervisorAgent",
        "KnowledgeAgent",
        "VerificationAgent",
    ]
    assert result["trace"][1]["selected_tools"] == ["knowledge_retrieval"]
    required_trace_fields = {
        "agent",
        "selected_tools",
        "tool_outcome",
        "source_citations",
        "latency_ms",
    }
    assert all(
        required_trace_fields.issubset(event) and isinstance(event["latency_ms"], float)
        for event in result["trace"]
    )


def test_multistep_plan_pauses_for_approval_then_verifies(monkeypatch):
    _set_plan(
        monkeypatch,
        [
            _task(
                "knowledge",
                "knowledge_retrieval",
                {"query": "VPN incident steps"},
            ),
            _task(
                "diagnostic",
                "system_health",
                {"system_name": "VPN"},
            ),
            _task(
                "action",
                "create_ticket",
                {
                    "issue_type": "vpn_failure",
                    "description": "VPN is degraded after checking the policy.",
                    "priority": "High",
                },
                "if_system_degraded",
            ),
        ],
    )
    calls = []

    def fake_execute(tool, arguments, **kwargs):
        calls.append((tool, kwargs.get("approved", False)))
        if tool == "knowledge_retrieval":
            return {
                "answer": "Report the outage [vpn_access.md#chunk-4].",
                "sources": ["vpn_access.md"],
                "citations": [{"citation": "[vpn_access.md#chunk-4]"}],
            }
        if tool == "system_health":
            return {"system": "VPN", "status": "Degraded - investigating"}
        assert kwargs["approved"] is True
        return {"ticket_id": "TCK-1234ABCD", "priority": "High"}

    monkeypatch.setattr(workflow_module, "execute_tool", fake_execute)
    workflow = LangGraphWorkflow(checkpoint_path=":memory:")
    try:
        pending = workflow.run("Check policy and VPN, ticket only if degraded.", session_id="multi")
        assert pending["needs_confirmation"] is True
        assert pending["pending_action"]["tool"] == "create_ticket"
        assert [call[0] for call in calls] == [
            "knowledge_retrieval",
            "system_health",
        ]

        result = workflow.run(None, session_id="multi", confirmation=True)
        with pytest.raises(ValueError, match="No action is awaiting confirmation"):
            workflow.run(None, session_id="multi", confirmation=True)
    finally:
        workflow.close()

    assert [call[0] for call in calls].count("create_ticket") == 1
    assert "TCK-1234ABCD" in result["answer"]
    assert "[vpn_access.md#chunk-4]" in result["citations"]
    assert {event["agent"] for event in result["trace"]} >= {
        "SupervisorAgent",
        "KnowledgeAgent",
        "DiagnosticAgent",
        "DecisionAgent",
        "ActionAgent",
        "VerificationAgent",
    }


def test_healthy_status_does_not_alone_suppress_ongoing_user_issue(monkeypatch):
    _set_plan(
        monkeypatch,
        [
            _task(
                "knowledge",
                "knowledge_retrieval",
                {"query": "VPN disconnection troubleshooting and escalation policy"},
            ),
            _task("diagnostic", "system_health", {"system_name": "VPN"}),
            _task(
                "action",
                "create_ticket",
                {
                    "issue_type": "vpn_failure",
                    "description": "VPN connection failure.",
                    "priority": "Medium",
                },
                "if_system_degraded",
            ),
        ],
        decision="clarify",
    )
    calls = []

    def fake_execute(tool, arguments, **kwargs):
        calls.append(tool)
        if tool == "system_health":
            return {"system": "VPN", "status": "Healthy"}
        return {
            "answer": "Follow the VPN troubleshooting checklist before escalation.",
            "raw_context": "Restart the client and confirm network stability.",
            "sources": ["vpn_access.md"],
            "citations": [{"citation": "[vpn_access.md#chunk-1]"}],
        }

    monkeypatch.setattr(workflow_module, "execute_tool", fake_execute)
    workflow = LangGraphWorkflow(checkpoint_path=":memory:")
    try:
        result = workflow.run(
            "My VPN keeps disconnecting. Create a ticket if necessary.",
            session_id="healthy",
        )
    finally:
        workflow.close()

    assert result.get("needs_confirmation") is not True
    assert calls == ["knowledge_retrieval", "system_health"]
    assert result["answer"] == "Which troubleshooting steps have you tried?"
    assert "create_ticket" not in calls
    assert any(event["agent"] == "DecisionAgent" for event in result["trace"])


def test_conditional_ticket_is_skipped_when_evidence_says_not_needed(monkeypatch):
    _set_plan(
        monkeypatch,
        [
            _task("diagnostic", "system_health", {"system_name": "VPN"}),
            _task(
                "action",
                "create_ticket",
                {
                    "issue_type": "vpn_failure",
                    "description": "VPN service status request.",
                    "priority": "Low",
                },
                "if_system_degraded",
            ),
        ],
        decision="do_not_create",
    )
    calls = []
    monkeypatch.setattr(
        workflow_module,
        "execute_tool",
        lambda tool, *args, **kwargs: calls.append(tool)
        or {"system": "VPN", "status": "Healthy"},
    )
    workflow = LangGraphWorkflow(checkpoint_path=":memory:")
    try:
        result = workflow.run(
            "Check VPN status; create a ticket only if it is needed.",
            session_id="not-needed",
        )
    finally:
        workflow.close()

    assert calls == ["system_health"]
    assert "available evidence did not justify" in result["answer"]
    assert "create_ticket" not in calls


def test_conditional_ticket_creation_requires_confirmation_and_can_be_rejected(
    monkeypatch,
):
    _set_plan(
        monkeypatch,
        [
            _task("diagnostic", "system_health", {"system_name": "VPN"}),
            _task(
                "action",
                "create_ticket",
                {
                    "issue_type": "vpn_failure",
                    "description": "Persistent VPN failures after troubleshooting.",
                    "priority": "High",
                },
                "if_necessary",
            ),
        ],
    )
    calls = []

    def fake_execute(tool, arguments, **kwargs):
        calls.append((tool, kwargs.get("approved", False)))
        if tool == "system_health":
            return {"system": "VPN", "status": "Degraded - investigating"}
        return {"ticket_id": "TCK-1234ABCD"}

    monkeypatch.setattr(workflow_module, "execute_tool", fake_execute)
    workflow = LangGraphWorkflow(checkpoint_path=":memory:")
    try:
        pending = workflow.run(
            "VPN is still failing after troubleshooting; create a ticket if necessary.",
            session_id="conditional-reject",
        )
        assert pending["needs_confirmation"] is True
        result = workflow.run(None, session_id="conditional-reject", confirmation=False)
    finally:
        workflow.close()

    assert calls == [("system_health", False)]
    assert "approval was declined" in result["answer"]


def test_conditional_decision_considers_policy_and_diagnostic_results(monkeypatch):
    tasks = [
        _task(
            "knowledge",
            "knowledge_retrieval",
            {"query": "VPN troubleshooting and escalation"},
        ),
        _task("diagnostic", "system_health", {"system_name": "VPN"}),
        _task(
            "action",
            "create_ticket",
            {
                "issue_type": "vpn_failure",
                "description": "VPN continues to fail after policy troubleshooting.",
                "priority": "High",
            },
            "if_necessary",
        ),
    ]
    _set_plan(monkeypatch, tasks)
    observed_decision = []

    def fake_call(prompt, system):
        if system == workflow_module._DECISION_SYSTEM:
            observed_decision.append(json.loads(prompt))
            return json.dumps(
                {"decision": "create_ticket", "clarification_question": None}
            )
        return json.dumps({"tasks": tasks, "clarification_question": None})

    monkeypatch.setattr(workflow_module, "call_llm", fake_call)

    def fake_execute(tool, arguments, **kwargs):
        if tool == "knowledge_retrieval":
            return {
                "answer": "Try restarting the VPN client before escalation.",
                "raw_context": "Restart the VPN client; then contact support if it persists.",
                "sources": ["vpn_access.md"],
                "citations": [{"citation": "[vpn_access.md#chunk-4]"}],
            }
        if tool == "system_health":
            return {"system": "VPN", "status": "Degraded - investigating"}
        return {"ticket_id": "TCK-1234ABCD"}

    monkeypatch.setattr(workflow_module, "execute_tool", fake_execute)
    workflow = LangGraphWorkflow(checkpoint_path=":memory:")
    try:
        result = workflow.run(
            "VPN still fails after restarting the client; create a ticket if needed.",
            session_id="decision-evidence",
        )
    finally:
        workflow.close()

    assert result["needs_confirmation"] is True
    evidence = observed_decision[0]
    assert evidence["tool_results"][0]["policy_context"].startswith("Restart the VPN")
    assert evidence["tool_results"][1]["status"] == "Degraded - investigating"


def test_conditional_decision_api_failure_fails_closed(monkeypatch):
    plan = {
        "tasks": [
            _task("diagnostic", "system_health", {"system_name": "VPN"}),
            _task(
                "action",
                "create_ticket",
                {
                    "issue_type": "vpn_failure",
                    "description": "VPN issue.",
                    "priority": "High",
                },
                "if_necessary",
            ),
        ],
        "clarification_question": None,
    }

    def fake_call(prompt, system):
        if system == workflow_module._DECISION_SYSTEM:
            raise RuntimeError("private provider detail")
        return json.dumps(plan)

    calls = []
    monkeypatch.setattr(workflow_module, "call_llm", fake_call)
    monkeypatch.setattr(
        workflow_module,
        "execute_tool",
        lambda tool, *args, **kwargs: calls.append(tool)
        or {"system": "VPN", "status": "Degraded - investigating"},
    )
    workflow = LangGraphWorkflow(checkpoint_path=":memory:", max_retries=1)
    try:
        result = workflow.run(
            "VPN is failing; create a ticket only if necessary.",
            session_id="decision-api-failure",
        )
    finally:
        workflow.close()

    assert calls == ["system_health"]
    assert "couldn't determine whether a ticket is justified" in result["answer"]
    assert result["trace"][-2]["agent"] == "DecisionAgent"
    assert "private provider detail" not in json.dumps(result)


def test_declined_action_never_calls_ticket_tool(monkeypatch):
    _set_plan(
        monkeypatch,
        [
            _task(
                "action",
                "create_ticket",
                {
                    "issue_type": "hardware_request",
                    "description": "Replace the damaged laptop.",
                    "priority": "High",
                },
                "always",
            )
        ],
    )
    calls = []
    monkeypatch.setattr(
        workflow_module,
        "execute_tool",
        lambda tool, *args, **kwargs: calls.append(tool) or {},
    )
    workflow = LangGraphWorkflow(checkpoint_path=":memory:")
    try:
        pending = workflow.run("Replace my laptop.", session_id="decline")
        result = workflow.run(None, session_id="decline", confirmation=False)
    finally:
        workflow.close()

    assert pending["needs_confirmation"] is True
    assert calls == []
    assert "approval was declined" in result["answer"]


def test_supervisor_requests_clarification_without_calling_tools(monkeypatch):
    _set_plan(monkeypatch, [], question="Which system should I check?")
    monkeypatch.setattr(
        workflow_module,
        "execute_tool",
        lambda *args, **kwargs: pytest.fail("No tool should run"),
    )
    workflow = LangGraphWorkflow(checkpoint_path=":memory:")
    try:
        result = workflow.run("Check it.", session_id="clarify")
    finally:
        workflow.close()

    assert result["answer"] == "Which system should I check?"
    assert result["trace"][-1]["agent"] == "ClarificationAgent"


def test_conversation_checkpoint_isolated_by_session(monkeypatch):
    observed_prompts = []

    def fake_plan(prompt, system):
        observed_prompts.append(json.loads(prompt))
        return json.dumps(
            {
                "tasks": [],
                "clarification_question": "What detail can you provide?",
            }
        )

    monkeypatch.setattr(workflow_module, "call_llm", fake_plan)
    workflow = LangGraphWorkflow(checkpoint_path=":memory:")
    try:
        workflow.run("First session question", session_id="session-a")
        workflow.run("Follow-up question", session_id="session-a")
        workflow.run("Independent question", session_id="session-b")
    finally:
        workflow.close()

    assert observed_prompts[0]["recent_conversation"] == []
    assert any(
        item["content"] == "First session question"
        for item in observed_prompts[1]["recent_conversation"]
    )
    assert observed_prompts[2]["recent_conversation"] == []


def test_sqlite_checkpoint_survives_workflow_recreation(monkeypatch, tmp_path):
    observed_prompts = []

    def fake_plan(prompt, system):
        observed_prompts.append(json.loads(prompt))
        return json.dumps(
            {
                "tasks": [],
                "clarification_question": "Could you clarify?",
            }
        )

    monkeypatch.setattr(workflow_module, "call_llm", fake_plan)
    checkpoint_path = str(tmp_path / "workflow.sqlite")
    first = LangGraphWorkflow(checkpoint_path=checkpoint_path)
    first.run("Remember this request", session_id="persistent")
    first.close()

    second = LangGraphWorkflow(checkpoint_path=checkpoint_path)
    try:
        second.run("Continue the request", session_id="persistent")
    finally:
        second.close()

    assert any(
        item["content"] == "Remember this request"
        for item in observed_prompts[1]["recent_conversation"]
    )


def test_planner_retries_api_failure_with_safe_response(monkeypatch):
    calls = []

    def failing_api(prompt, system):
        calls.append(prompt)
        raise RuntimeError("private token value should not be logged")

    monkeypatch.setattr(workflow_module, "call_llm", failing_api)
    workflow = LangGraphWorkflow(checkpoint_path=":memory:", max_retries=1)
    try:
        result = workflow.run("Please diagnose this.", session_id="api-failure")
    finally:
        workflow.close()

    assert len(calls) == 2
    assert result["trace"][0]["tool_outcome"] == "planning_error"
    assert "private token value" not in json.dumps(result)
    assert "couldn't safely plan" in result["answer"]


def test_tool_failure_is_reported_without_leaking_exception(monkeypatch):
    _set_plan(
        monkeypatch,
        [
            _task(
                "diagnostic",
                "system_health",
                {"system_name": "VPN"},
            )
        ],
    )

    def failing_tool(*args, **kwargs):
        raise RuntimeError("credential=not-for-trace")

    monkeypatch.setattr(workflow_module, "execute_tool", failing_tool)
    workflow = LangGraphWorkflow(checkpoint_path=":memory:")
    try:
        result = workflow.run("Check VPN health.", session_id="tool-failure")
    finally:
        workflow.close()

    assert "failed safely" in result["answer"]
    assert "credential=not-for-trace" not in json.dumps(result)
    assert result["trace"][1]["tool_outcome"] == "error"


def test_execution_step_limit_and_planner_retries_are_bounded(monkeypatch):
    calls = []
    plan = json.dumps(
        {
            "tasks": [
                _task("diagnostic", "system_health", {"system_name": "VPN"}),
                _task("diagnostic", "system_health", {"system_name": "Email"}),
            ],
            "clarification_question": None,
        }
    )
    monkeypatch.setattr(
        workflow_module,
        "call_llm",
        lambda prompt, system: calls.append(prompt) or plan,
    )
    monkeypatch.setattr(
        workflow_module,
        "execute_tool",
        lambda *args, **kwargs: pytest.fail("Over-limit plan must not execute"),
    )
    workflow = LangGraphWorkflow(
        checkpoint_path=":memory:",
        max_steps=3,
        max_retries=1,
    )
    try:
        result = workflow.run("Check multiple systems.", session_id="step-limit")
    finally:
        workflow.close()

    assert len(calls) == 2
    assert result["trace"][0]["tool_outcome"] == "planning_error"
    assert "couldn't safely plan" in result["answer"]


def test_invalid_conditional_plan_requires_evidence_before_action():
    plan = {
        "tasks": [
            _task(
                "action",
                "create_ticket",
                {
                    "issue_type": "vpn_failure",
                    "description": "VPN issue.",
                    "priority": "Medium",
                },
                "if_necessary",
            )
        ],
        "clarification_question": None,
    }

    with pytest.raises(
        workflow_module.PlanValidationError,
        match="without a preceding evidence task",
    ) as exc_info:
        workflow_module._validate_plan(json.dumps(plan), max_steps=8)

    assert exc_info.value.code == "condition_requires_evidence"


def test_planner_retry_receives_specific_validation_feedback(monkeypatch):
    invalid_plan = {
        "tasks": [
            _task(
                "action",
                "create_ticket",
                {
                    "issue_type": "vpn_failure",
                    "description": "VPN issue.",
                    "priority": "Medium",
                },
                "if_needed",
            )
        ],
        "clarification_question": None,
    }
    valid_plan = {
        "tasks": [
            _task("diagnostic", "system_health", {"system_name": "VPN"}),
            _task(
                "action",
                "create_ticket",
                {
                    "issue_type": "vpn_failure",
                    "description": "VPN issue.",
                    "priority": "Medium",
                },
                "if_necessary",
            ),
        ],
        "clarification_question": None,
    }
    prompts = []

    def fake_call(prompt, system):
        prompts.append(prompt)
        if system == workflow_module._DECISION_SYSTEM:
            return json.dumps(
                {"decision": "do_not_create", "clarification_question": None}
            )
        return json.dumps(invalid_plan if len(prompts) == 1 else valid_plan)

    monkeypatch.setattr(workflow_module, "call_llm", fake_call)
    monkeypatch.setattr(
        workflow_module,
        "execute_tool",
        lambda *args, **kwargs: {"system": "VPN", "status": "Healthy"},
    )
    workflow = LangGraphWorkflow(checkpoint_path=":memory:", max_retries=1)
    try:
        result = workflow.run("Check VPN and create a ticket only if needed.", session_id="retry-feedback")
    finally:
        workflow.close()

    assert "action_condition" in prompts[1]
    assert result["trace"][0]["tool_outcome"] == "planned"


@pytest.mark.parametrize(
    "tool,arguments",
    [
        ("unknown", {}),
        (
            "system_health",
            {"system_name": "VPN", "unexpected": "field"},
        ),
        (
            "create_ticket",
            {
                "issue_type": "vpn_failure",
                "description": "VPN issue",
                "priority": "Critical",
            },
        ),
    ],
)
def test_tool_schemas_reject_unknown_or_invalid_arguments(tool, arguments):
    with pytest.raises(ToolValidationError):
        execute_tool(tool, arguments)


def test_ticket_creation_tool_requires_approval():
    with pytest.raises(ToolValidationError, match="requires explicit human approval"):
        execute_tool(
            "create_ticket",
            {
                "issue_type": "vpn_failure",
                "description": "VPN issue",
                "priority": "High",
            },
        )


def test_read_only_tools_are_validated_and_callable(monkeypatch):
    monkeypatch.setattr(
        workflow_tools,
        "get_ticket_status",
        lambda ticket_id: {"ticket_id": ticket_id, "status": "Open"},
    )
    fake_retriever = SimpleNamespace(
        handle=lambda query: {"answer": f"Found: {query}", "sources": []}
    )

    assert execute_tool(
        "system_health", {"system_name": "VPN"}
    ) == {"system": "VPN", "status": "Healthy"}
    assert execute_tool(
        "ticket_status", {"ticket_id": "tck-1234abcd"}
    ) == {"ticket_id": "TCK-1234ABCD", "status": "Open"}
    assert execute_tool(
        "knowledge_retrieval",
        {"query": "VPN policy"},
        retriever_agent=fake_retriever,
    ) == {"answer": "Found: VPN policy", "sources": []}


def test_ticket_creation_idempotency_key_prevents_duplicate_ticket(monkeypatch):
    monkeypatch.setattr(ticket_server, "LOCAL_MODE", True)
    key = "test-idempotency-key-phase-three"
    first = ticket_server.create_ticket(
        "vpn_failure", "VPN issue", "High", confirmed=True, idempotency_key=key
    )
    second = ticket_server.create_ticket(
        "vpn_failure", "VPN issue", "High", confirmed=True, idempotency_key=key
    )

    assert first["ticket_id"] == second["ticket_id"]
    assert ticket_server.get_ticket_status(first["ticket_id"])["ticket_id"] == first["ticket_id"]


def test_ticket_server_rejects_unconfirmed_direct_calls():
    with pytest.raises(PermissionError, match="Explicit human approval"):
        ticket_server.create_ticket("vpn_failure", "VPN issue", "High")
    response = ticket_server.lambda_handler(
        {
            "action": "create",
            "issue_type": "vpn_failure",
            "description": "VPN issue",
            "priority": "High",
        },
        None,
    )
    assert response["statusCode"] == 403


def test_approved_ticket_tool_uses_idempotent_creation(monkeypatch):
    monkeypatch.setattr(ticket_server, "LOCAL_MODE", True)
    arguments = {
        "issue_type": "vpn_failure",
        "description": "VPN issue",
        "priority": "High",
    }

    first = execute_tool(
        "create_ticket",
        arguments,
        approved=True,
        idempotency_key="approved-workflow-action",
    )
    second = execute_tool(
        "create_ticket",
        arguments,
        approved=True,
        idempotency_key="approved-workflow-action",
    )

    assert first["ticket_id"] == second["ticket_id"]


def test_baseline_action_agent_also_requires_confirmation(monkeypatch):
    ticket_calls = []
    monkeypatch.setattr(
        action_agent,
        "check_system_status",
        lambda system: {"system": system, "status": "Healthy"},
    )
    monkeypatch.setattr(
        action_agent,
        "create_ticket",
        lambda *args, **kwargs: ticket_calls.append(args)
        or {"ticket_id": "TCK-BASE1234"},
    )
    agent = action_agent.ActionAgent()

    pending = agent.handle("My laptop is broken", confirmed=False)
    assert pending["needs_confirmation"] is True
    assert ticket_calls == []

    completed = agent.handle("My laptop is broken", confirmed=True)
    assert "TCK-BASE1234" in completed["answer"]
    assert len(ticket_calls) == 1


def test_original_orchestrator_remains_selectable_as_baseline(monkeypatch):
    monkeypatch.setattr(
        baseline_module,
        "RetrieverAgent",
        lambda **kwargs: SimpleNamespace(),
    )
    monkeypatch.setattr(
        baseline_module,
        "ActionAgent",
        lambda: SimpleNamespace(),
    )

    baseline = workflow_module.create_orchestrator("baseline")

    assert isinstance(baseline, baseline_module.Orchestrator)


def test_mock_supervisor_returns_safe_structured_knowledge_plan():
    prompt = json.dumps(
        {
            "current_user_request": "What does the VPN policy say?",
            "recent_conversation": [],
        }
    )

    result = json.loads(_mock_llm(prompt, "Workflow supervisor"))

    assert result["tasks"][0]["node"] == "knowledge"
    assert result["tasks"][0]["arguments"]["query"] == (
        "What does the VPN policy say?"
    )
