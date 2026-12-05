"""Shared validation and direct execution for support tools."""

import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict

SERVER_DIR = Path(__file__).resolve().parents[1] / "mcp_servers"
if str(SERVER_DIR) not in sys.path:
    sys.path.append(str(SERVER_DIR))

from status_server import check_system_status
from ticket_server import (
    create_local_ticket as create_ticket,
    get_local_ticket_status as get_ticket_status,
)
from ticket_store import PRIORITIES, STATUSES, TicketStore, validate_session_id


class ToolValidationError(ValueError):
    """Raised when a planned tool call does not match its allowed schema."""

    def __init__(self, message: str, code: str = "invalid_tool_call") -> None:
        super().__init__(message)
        self.code = code


SUPPORTED_SYSTEM_NAMES = {
    "VPN",
    "HR Portal",
    "Email",
    "Asset Management System",
}
MUTATING_TOOLS = frozenset({"create_ticket", "update_ticket", "escalate_ticket"})
TICKET_FIELDS = {"issue_type", "description", "priority", "status", "resolution_details"}
_TOOL_FIELDS = {
    "knowledge_retrieval": {"query"},
    "system_health": {"system_name"},
    "ticket_status": {"ticket_id"},
    "create_ticket": {"issue_type", "description", "priority"},
    "list_tickets": set(),
    "update_ticket": {"ticket_id"},
    "escalate_ticket": {"ticket_id", "reason"},
    "ticket_analytics": set(),
}
_OPTIONAL_FIELDS = {
    "list_tickets": {"status", "limit", "offset"},
    "update_ticket": TICKET_FIELDS,
}


def tool_call_digest(tool_name: str, values: dict) -> str:
    return hashlib.sha256(json.dumps([tool_name, values], sort_keys=True).encode()).hexdigest()


def validate_tool_call(tool_name: str, arguments: Any) -> Dict[str, Any]:
    if tool_name not in _TOOL_FIELDS or not isinstance(arguments, dict):
        raise ToolValidationError(
            "The requested tool call is not supported.", "unsupported_tool"
        )
    required = _TOOL_FIELDS[tool_name]
    if not required <= arguments.keys() <= required | _OPTIONAL_FIELDS.get(tool_name, set()):
        raise ToolValidationError(
            "The tool arguments do not match the required schema.",
            "tool_argument_fields",
        )

    values: Dict[str, Any] = {}
    for key, value in arguments.items():
        if key in {"limit", "offset"}:
            minimum, maximum = (1, 100) if key == "limit" else (0, 1_000_000)
            if type(value) is not int or not minimum <= value <= maximum:
                raise ToolValidationError(
                    f"{key} must be an integer from {minimum} to {maximum}.",
                    "invalid_pagination",
                )
            values[key] = value
            continue
        if key == "resolution_details" and isinstance(value, str):
            values[key] = value.strip()
            continue
        if not isinstance(value, str) or not value.strip():
            raise ToolValidationError(
                "Tool arguments must be non-empty strings.", "empty_or_nonstring_argument"
            )
        values[key] = value.strip()

    if tool_name == "knowledge_retrieval":
        if len(values["query"]) > 2000:
            raise ToolValidationError(
                "The knowledge query exceeds the allowed length.", "query_too_long"
            )
    elif tool_name == "system_health":
        if values["system_name"] not in SUPPORTED_SYSTEM_NAMES:
            raise ToolValidationError(
                "The requested system is not on the status board.",
                "unknown_system",
            )
    if "ticket_id" in values:
        ticket_id = values["ticket_id"].upper()
        if not re.fullmatch(r"TCK-[A-F0-9]{8,32}", ticket_id):
            raise ToolValidationError("The ticket ID has an invalid format.", "invalid_ticket_id")
        values["ticket_id"] = ticket_id
    if "issue_type" in values:
        issue_type = values["issue_type"].lower()
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", issue_type):
            raise ToolValidationError("The issue type has an invalid format.", "invalid_issue_type")
        values["issue_type"] = issue_type
    if len(values.get("description", "")) > 1000:
        raise ToolValidationError("The ticket description exceeds the allowed length.", "description_too_long")
    if "priority" in values and values["priority"] not in PRIORITIES:
        raise ToolValidationError("Ticket priority must be Low, Medium, or High.", "invalid_priority")
    if "status" in values and values["status"] not in STATUSES:
        raise ToolValidationError("Invalid ticket status.", "invalid_status")
    for field in ("reason", "resolution_details"):
        if len(values.get(field, "")) > 1000:
            raise ToolValidationError(f"{field} exceeds the allowed length.", "ticket_text_too_long")
    if tool_name == "update_ticket" and not values.keys() & TICKET_FIELDS:
        raise ToolValidationError("Specify at least one ticket field to update.", "empty_update")
    return values


def execute_tool(
    tool_name: str,
    arguments: Any,
    *,
    approved: bool = False,
    idempotency_key: str = "",
    retriever_agent: Any = None,
    session_id: str = "default",
) -> Dict[str, Any]:
    validate_session_id(session_id)
    values = validate_tool_call(tool_name, arguments)
    if tool_name in MUTATING_TOOLS and approved is not True:
        operation = {
            "create_ticket": "creation", "update_ticket": "updates", "escalate_ticket": "escalation"
        }[tool_name]
        raise ToolValidationError(
            f"Ticket {operation} requires explicit human approval.",
            "approval_required",
        )

    if tool_name == "knowledge_retrieval":
        if retriever_agent is None:
            from retriever_agent import RetrieverAgent

            data_dir = Path(__file__).resolve().parents[2] / "data"
            retriever_agent = RetrieverAgent(data_dir=str(data_dir))
        return retriever_agent.handle(values["query"])
    if tool_name == "system_health":
        return check_system_status(values["system_name"])
    try:
        if tool_name == "ticket_status":
            owner = {} if session_id == "default" else {"session_id": session_id}
            return get_ticket_status(values["ticket_id"], **owner)
        if tool_name == "create_ticket":
            return create_ticket(
                **values,
                session_id=session_id,
                confirmed=approved,
                idempotency_key=idempotency_key or None,
            )
        store = TicketStore()
        if tool_name == "list_tickets":
            return store.list(
                session_id, values.get("status"), values.get("limit", 20), values.get("offset", 0)
            )
        if tool_name == "ticket_analytics":
            return store.analytics(session_id)
        return store.mutate(tool_name, session_id, values, idempotency_key)
    except sqlite3.Error as exc:
        raise RuntimeError("Ticket storage operation failed.") from exc
