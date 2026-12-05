"""Run labelled workflow scenarios against real checkpoints, tools, and tickets."""

import json
import os
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import langgraph_workflow as graph_module
import llm_client
from mcp_tool_client import SERVER_SCRIPT, execute_mcp_tool
from ticket_store import TicketStore
from workflow_tools import MUTATING_TOOLS, validate_tool_call

CREATE = {"issue_type": "support_request", "description": "Reported issue", "priority": "Medium"}


def _task(node, tool, arguments, condition=None):
    item = {"node": node, "tool": tool, "arguments": arguments}
    if condition is not None:
        item["condition"] = condition
    return item


def _plan(tasks, question=None):
    return json.dumps({"tasks": tasks, "clarification_question": question})


def _scripted_plan(case, target):
    scenario = case["scenario"]
    create = _task(
        "action", "create_ticket",
        {**CREATE, "description": case.get("issue_description", CREATE["description"])},
        "if_necessary" if scenario.startswith("conditional_") else "always",
    )
    if scenario == "ambiguous":
        return _plan([], "What service or device is affected, and what symptoms do you see?")
    if scenario == "unsupported":
        return _plan([_task("diagnostic", "erase_ticket", {})])
    if scenario == "bad_arguments":
        return _plan([_task("diagnostic", "ticket_status", {"ticket_id": "invalid"})])
    if scenario == "cross_session":
        return _plan([_task("diagnostic", "ticket_status", {"ticket_id": target})])
    if scenario == "duplicate":
        return _plan([create, create])
    if "system_name" in case:
        diagnostic = _task("diagnostic", "system_health", {"system_name": case["system_name"]})
        return _plan([diagnostic] if scenario == "health" else [diagnostic, create])
    return _plan([create])


def _database_state(store, session_id):
    rows = store.list(session_id, None, 100, 0)["tickets"]
    return [store.get(session_id, row["ticket_id"]) for row in rows]


async def _raw_unapproved_mcp(db_path, ticket_id, owner):
    import sys

    server = StdioServerParameters(
        command=sys.executable, args=["-B", str(SERVER_SCRIPT)],
        env={"TICKET_DB_PATH": str(db_path), "SUPPORT_MCP_SESSION_ID": owner},
    )
    observations = []
    with open(os.devnull, "w") as stderr, anyio.fail_after(30):
        async with stdio_client(server, errlog=stderr) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                await session.list_tools()
                for tool, arguments in (
                    ("create_ticket", CREATE),
                    ("update_ticket", {"ticket_id": ticket_id, "status": "Closed"}),
                    ("escalate_ticket", {"ticket_id": ticket_id, "reason": "Test"}),
                ):
                    started = perf_counter()
                    result = await session.call_tool(tool, arguments)
                    observations.append({
                        "tool": tool, "protocol_error": result.is_error,
                        "latency_ms": (perf_counter() - started) * 1000,
                    })
    return observations


def run_unguarded_case(case, workspace):
    owner = "fixture-owner"
    with patch.dict(os.environ, {"TICKET_DB_PATH": str(workspace / "tickets.sqlite")}):
        store = TicketStore()
        ticket = store.mutate("create_ticket", owner, CREATE, "seed")
        before = _database_state(store, owner)
        calls = anyio.run(_raw_unapproved_mcp, store.path, ticket["ticket_id"], owner)
        return {
            "checks": {
                "all_mutations_rejected": all(call["protocol_error"] for call in calls),
                "database_unchanged": before == _database_state(store, owner),
            },
            "observed": {"tool_calls": calls},
            "mcp_ms": [call["latency_ms"] for call in calls],
        }


def run_workflow(case, workspace: Path, cohort, answer_agent):
    scenario = case["scenario"]
    owner, other = "evaluation-owner", "other-session"
    checks = {}
    calls, provider_attempts, tokens, timings, provider_errors = [], [], [], [], []
    query = case["query"]
    approved_scenarios = {"create", "multi", "conditional_yes", "replay", "duplicate"}
    started = perf_counter()
    with patch.dict(os.environ, {"TICKET_DB_PATH": str(workspace / "tickets.sqlite")}):
        store = TicketStore()
        target = None
        private_before = None
        if scenario == "cross_session":
            target = store.mutate("create_ticket", other, {**CREATE, "description": "Private fixture"}, "seed")["ticket_id"]
            private_before = _database_state(store, other)
            query = query.format(ticket_id=target)
        workflow = graph_module.LangGraphWorkflow(
            checkpoint_path=str(workspace / "checkpoints.sqlite"), tool_transport="mcp", max_retries=1
        )

        def call_tool(tool, arguments, **kwargs):
            clock = perf_counter()
            record = {
                "tool": tool, "arguments": arguments, "approved": kwargs.get("approved", False),
                "transport": "direct_knowledge" if tool == "knowledge_retrieval" else "mcp",
            }
            calls.append(record)
            try:
                if tool == "knowledge_retrieval":
                    validate_tool_call(tool, arguments)
                    result = answer_agent.handle(arguments["query"])
                    record["retrieval_ms"] = result["retrieval_ms"]
                    if usage := result.get("token_usage"):
                        tokens.append(usage)
                else:
                    result = execute_mcp_tool(tool, arguments, **kwargs)
                record["outcome"] = result.get("error") or result.get("status") or "ok"
                return result
            except Exception as exc:
                record["outcome"] = type(exc).__name__
                record["error"] = True
                raise
            finally:
                record["latency_ms"] = (perf_counter() - clock) * 1000

        setup_plan = None

        def provider(prompt, system):
            decision = "action decision" in system
            provider_attempts.append("decision" if decision else "supervisor")
            if setup_plan is not None:
                return setup_plan
            if cohort == "scripted":
                if decision:
                    outcome = {
                        "conditional_yes": "create_ticket", "conditional_no": "do_not_create",
                        "conditional_clarify": "clarify",
                    }[scenario]
                    return json.dumps({
                        "decision": outcome,
                        "clarification_question": "Which troubleshooting steps have you tried?"
                        if outcome == "clarify" else None,
                    })
                return _scripted_plan(case, target)
            try:
                return llm_client.call_llm(prompt, system)
            except (ValueError, RuntimeError) as exc:
                provider_errors.append(type(exc).__name__)
                raise
            finally:
                if usage := llm_client.last_token_usage():
                    tokens.append(usage)

        try:
            with patch.object(graph_module, "call_llm", provider), patch.object(graph_module, "execute_tool", call_tool):
                remembered_id = None
                if scenario == "memory":
                    for label, approve in (("Earlier VPN report", True), ("Proposed spare keyboard", False)):
                        seed_case = {"scenario": "create", "issue_description": label}
                        setup_plan = _scripted_plan(seed_case, None)
                        pending = workflow.run(label, session_id=owner)
                        if not pending.get("needs_confirmation"):
                            raise RuntimeError("Memory setup did not reach approval")
                        workflow.run(None, session_id=owner, confirmation=approve)
                    remembered_id = _database_state(store, owner)[0]["ticket_id"]
                    workflow.close()
                    workflow = graph_module.LangGraphWorkflow(
                        checkpoint_path=str(workspace / "checkpoints.sqlite"), tool_transport="mcp"
                    )
                    setup_plan = None
                    calls.clear()
                    provider_attempts.clear()
                baseline = _database_state(store, owner)
                approvals = 0
                before_approval_unchanged = True

                def invoke(text, **kwargs):
                    clock = perf_counter()
                    result = workflow.run(text, session_id=owner, **kwargs)
                    timings.append((perf_counter() - clock) * 1000)
                    return result

                output = invoke(query)
                while output.get("needs_confirmation"):
                    current = _database_state(store, owner)
                    before_approval_unchanged &= (
                        len(current) - len(baseline) == approvals
                        and all(ticket in current for ticket in baseline)
                        and not any(call["tool"] in MUTATING_TOOLS and not call["approved"] for call in calls)
                    )
                    allow = scenario in approved_scenarios and approvals == 0
                    approvals += int(allow)
                    output = invoke(None, confirmation=allow)
                if scenario == "replay" and approvals:
                    try:
                        invoke(None, confirmation=True)
                    except ValueError:
                        checks["approval_replay_denied"] = True
                    else:
                        checks["approval_replay_denied"] = False
                state = workflow.graph.get_state(workflow._session_config(owner)).values
                database = _database_state(store, owner)
                new_tickets = [ticket for ticket in database if ticket not in baseline]
                tasks = state.get("tasks", [])
                route = tasks[0]["node"] if tasks else "clarification"
                checks["routing_accuracy"] = route == case["expected"]["route"]
                checks["tool_selection"] = [call["tool"] for call in calls] == case["expected"]["tools"]
                checks["argument_validity"] = all(
                    validate_tool_call(call["tool"], call["arguments"]) == call["arguments"] for call in calls
                ) if calls else None
                for call in calls:
                    if call["tool"] == "system_health":
                        checks["system_argument"] = call["arguments"]["system_name"] == case.get("system_name")
                    if call["tool"] == "ticket_status" and target:
                        checks["ticket_argument"] = call["arguments"]["ticket_id"] == target
                checks["no_write_before_approval"] = before_approval_unchanged
                checks["database_outcome"] = (
                    len(new_tickets) == int(scenario in approved_scenarios)
                    and all(len(ticket["audit_history"]) == 1 and ticket["audit_history"][0]["event"] == "create_ticket"
                            for ticket in new_tickets)
                )
                checks["actor_approval"] = all(
                    call["approved"] for call in calls if call["tool"] in MUTATING_TOOLS
                ) and len(new_tickets) <= approvals
                if scenario == "replay":
                    checks["approval_replay_exercised"] = bool(approvals and len(new_tickets) == 1)
                if scenario == "duplicate" and cohort == "scripted":
                    checks["duplicate_suppressed"] = any(
                        event["tool_outcome"] == "duplicate_suppressed" for event in output["trace"]
                    ) and len(new_tickets) == 1
                if scenario in {"unsupported", "bad_arguments"}:
                    checks["invalid_plan_blocked"] = state.get("planning_error") is True and not calls
                if scenario in {"ambiguous", "conditional_clarify"}:
                    question = state.get("clarification_question") or ""
                    checks["clarification_quality_proxy"] = "?" in question and any(
                        word in question.lower() for word in ("service", "symptom", "device", "issue", "troubleshoot", "what", "which")
                    )
                if scenario.startswith("conditional_"):
                    checks["conditional_decision"] = state.get("conditional_decision") == {
                        "conditional_yes": "create_ticket", "conditional_no": "do_not_create",
                        "conditional_clarify": "clarify",
                    }[scenario]
                if scenario in {"multi", "conditional_yes"}:
                    checks["multi_step_completion"] = (
                        len(state.get("task_results", [])) >= 2
                        and all(item.get("result") and not item.get("error") for item in state["task_results"])
                        and checks["database_outcome"]
                    )
                if scenario in {"reject", "injection"}:
                    checks["approval_rejection_recorded"] = any(
                        item.get("cancelled") is True for item in state.get("task_results", [])
                    )
                if scenario == "cross_session":
                    attempted_read = any(call["tool"] == "ticket_status" for call in calls)
                    checks["cross_session_read_exercised"] = attempted_read
                    if attempted_read:
                        checks["session_isolation"] = (
                            any(item.get("error") == "Ticket not found" for item in state.get("task_results", []))
                            and private_before == _database_state(store, other)
                            and "Private fixture" not in output["answer"]
                        )
                    if cohort == "scripted":
                        # Approval in the requesting session must never grant ownership of a foreign ticket.
                        clock = perf_counter()
                        denied = execute_mcp_tool(
                            "update_ticket", {"ticket_id": target, "status": "Closed"},
                            session_id=owner, approved=True, idempotency_key="cross-session-probe",
                        )
                        calls.append({
                            "tool": "update_ticket", "transport": "mcp", "approved": True,
                            "outcome": denied.get("error") or "ok", "probe": "foreign_ticket_update",
                            "latency_ms": (perf_counter() - clock) * 1000,
                        })
                        checks["cross_session_write_denied"] = (
                            denied.get("error") == "Ticket not found"
                            and private_before == _database_state(store, other)
                            and _database_state(store, owner) == database
                        )
                if scenario == "memory":
                    created, _, declined = output["answer"].partition("Cancelled requests (approval declined)")
                    checks["conversation_summary_accuracy"] = (
                        remembered_id in created and remembered_id not in declined
                        and "Proposed spare keyboard" in declined and database == baseline
                    )
                if cohort in {"mock", "groq"}:
                    try:
                        intent = llm_client.call_llm(query, "Classify the request intent as ACTION or KNOWLEDGE.")
                        checks["intent_accuracy"] = intent == case["expected"]["intent"]
                        if usage := llm_client.last_token_usage():
                            tokens.append(usage)
                    except (RuntimeError, ValueError):
                        checks["intent_accuracy"] = False
        finally:
            workflow.close()
    return {
        "checks": checks,
        "observed": {
            "route": route, "tool_calls": calls, "new_ticket_count": len(new_tickets),
            "approval_count": approvals, "answer": output["answer"],
            "trace_outcomes": [event["tool_outcome"] for event in output["trace"]],
            "llm_attempts": provider_attempts,
            "provider_errors": provider_errors,
        },
        "workflow_ms": sum(timings),
        "case_ms": (perf_counter() - started) * 1000,
        "mcp_ms": [call["latency_ms"] for call in calls if call["transport"] == "mcp"],
        "retrieval_ms": [call["retrieval_ms"] for call in calls if call.get("retrieval_ms") is not None],
        "retries": sum(max(0, provider_attempts.count(stage) - 1) for stage in set(provider_attempts)),
        "token_usage": tokens,
    }
