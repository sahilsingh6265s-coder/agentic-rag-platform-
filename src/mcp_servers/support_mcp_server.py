"""Local support tools exposed over Model Context Protocol stdio."""

import hmac
import os
from pathlib import Path
import sys
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

sys.path.append(str(Path(__file__).resolve().parents[1] / "agents"))
from workflow_tools import MUTATING_TOOLS, execute_tool, tool_call_digest, validate_tool_call

server = MCPServer("Enterprise Support Tools")
read_only = ToolAnnotations(read_only_hint=True, open_world_hint=False)
writes = ToolAnnotations(read_only_hint=False, idempotent_hint=True, open_world_hint=False)

TicketID = Annotated[str, Field(pattern=r"^[Tt][Cc][Kk]-[A-Fa-f0-9]{8,32}$")]
IssueType = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")]
TicketText = Annotated[str, Field(min_length=1, max_length=1000)]
Resolution = Annotated[str, Field(max_length=1000)]
Priority = Literal["Low", "Medium", "High"]
Status = Literal["Open", "In Progress", "Escalated", "Resolved", "Closed"]


def _dispatch(tool: str, **arguments: Any) -> dict[str, Any]:
    values = validate_tool_call(tool, {key: value for key, value in arguments.items() if value is not None})
    approved = False
    operation_key = ""
    if tool in MUTATING_TOOLS:
        grant = os.environ.get("SUPPORT_MCP_APPROVED_CALL", "")
        approved = hmac.compare_digest(grant, tool_call_digest(tool, values))
        operation_key = os.environ.get("SUPPORT_MCP_OPERATION_KEY", "")
        if not approved or not operation_key:
            raise PermissionError("This ticket change requires approval from the local host.")
    return execute_tool(
        tool,
        values,
        approved=approved,
        idempotency_key=operation_key,
        session_id=os.environ.get("SUPPORT_MCP_SESSION_ID", "default"),
    )


@server.tool(annotations=writes)
def create_ticket(issue_type: IssueType, description: TicketText, priority: Priority) -> dict[str, Any]:
    """Create an Open ticket owned by the current support session."""
    return _dispatch("create_ticket", issue_type=issue_type, description=description, priority=priority)


@server.tool(annotations=read_only)
def ticket_status(ticket_id: TicketID) -> dict[str, Any]:
    """Read a ticket, its resolution details, and its audit history."""
    return _dispatch("ticket_status", ticket_id=ticket_id)


@server.tool(annotations=read_only)
def list_tickets(
    status: Status | None = None,
    limit: Annotated[int, Field(strict=True, ge=1, le=100)] = 20,
    offset: Annotated[int, Field(strict=True, ge=0, le=1_000_000)] = 0,
) -> dict[str, Any]:
    """List current-session tickets in descending update order."""
    return _dispatch("list_tickets", status=status, limit=limit, offset=offset)


@server.tool(annotations=writes)
def update_ticket(
    ticket_id: TicketID,
    status: Status | None = None,
    priority: Priority | None = None,
    issue_type: IssueType | None = None,
    description: TicketText | None = None,
    resolution_details: Resolution | None = None,
) -> dict[str, Any]:
    """Change the supplied fields of a ticket owned by the current session."""
    return _dispatch(
        "update_ticket", ticket_id=ticket_id, status=status, priority=priority,
        issue_type=issue_type, description=description, resolution_details=resolution_details,
    )


@server.tool(annotations=writes)
def escalate_ticket(ticket_id: TicketID, reason: TicketText) -> dict[str, Any]:
    """Raise an active ticket to High priority and record the escalation reason."""
    return _dispatch("escalate_ticket", ticket_id=ticket_id, reason=reason)


@server.tool(annotations=read_only)
def system_health(
    system_name: Literal["VPN", "HR Portal", "Email", "Asset Management System"],
) -> dict[str, Any]:
    """Check the simulated status of a supported system."""
    return _dispatch("system_health", system_name=system_name)


@server.tool(annotations=read_only)
def knowledge_retrieval(query: Annotated[str, Field(min_length=1, max_length=2000)]) -> dict[str, Any]:
    """Retrieve IT policy evidence and answer using the configured RAG pipeline."""
    return _dispatch("knowledge_retrieval", query=query)


@server.tool(annotations=read_only)
def ticket_analytics() -> dict[str, Any]:
    """Count current-session tickets by status, priority, and issue category."""
    return _dispatch("ticket_analytics")


if __name__ == "__main__":
    server.run(transport="stdio")
