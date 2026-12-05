"""
Ticket MCP Server
==================
Goal: This is the piece that makes the system "agentic" rather than just
"conversational." It exposes real, callable tools (create a ticket, check
ticket status) that an agent can invoke to actually DO something, not
just talk about it.

The stdio MCP server and direct Python adapter share the local SQLite store.
The legacy Lambda entry point can persist tickets to DynamoDB.
"""

import os
import json
import hashlib
import uuid
from datetime import datetime, timezone
from typing import Optional

if __package__:
    from .ticket_store import TicketStore, validate_session_id
else:
    from ticket_store import TicketStore, validate_session_id

LOCAL_MODE = os.environ.get("LOCAL_MODE", "true").lower() == "true"

TOOL_SCHEMA = {
    "name": "create_ticket",
    "description": "Creates a support ticket for an issue that could not be auto-resolved.",
    "parameters": {
        "issue_type": "string (e.g. 'password_reset', 'vpn_failure', 'hardware_request')",
        "description": "string - details of the issue",
        "priority": "string - one of Low, Medium, High",
    },
}


def create_local_ticket(
    issue_type: str,
    description: str,
    priority: str = "Medium",
    confirmed: bool = False,
    idempotency_key: Optional[str] = None,
    *,
    session_id: str = "default",
) -> dict:
    if confirmed is not True:
        raise PermissionError("Explicit human approval is required to create a ticket.")
    return TicketStore().mutate(
        "create_ticket",
        session_id,
        {"issue_type": issue_type, "description": description, "priority": priority},
        idempotency_key if idempotency_key is not None else uuid.uuid4().hex,
    )


def create_ticket(
    issue_type: str,
    description: str,
    priority: str = "Medium",
    confirmed: bool = False,
    idempotency_key: Optional[str] = None,
    *,
    session_id: str = "default",
) -> dict:
    if LOCAL_MODE:
        return create_local_ticket(
            issue_type, description, priority, confirmed, idempotency_key, session_id=session_id
        )
    if confirmed is not True:
        raise PermissionError("Explicit human approval is required to create a ticket.")
    validate_session_id(session_id)

    ticket_id = (
        f"TCK-{hashlib.sha256(json.dumps([session_id, idempotency_key]).encode()).hexdigest()[:32].upper()}"
        if idempotency_key
        else f"TCK-{uuid.uuid4().hex[:8].upper()}"
    )
    now = datetime.now(timezone.utc).isoformat()
    ticket = {
        "ticket_id": ticket_id,
        "session_id": session_id,
        "issue_type": issue_type,
        "description": description,
        "priority": priority,
        "status": "Open",
        "created_at": now,
        "updated_at": now,
        "resolution_details": "",
    }
    return _dynamodb_put(ticket)


def get_local_ticket_status(ticket_id: str, *, session_id: str = "default") -> dict:
    return TicketStore().get(session_id, ticket_id)


def get_ticket_status(ticket_id: str, *, session_id: str = "default") -> dict:
    if LOCAL_MODE:
        return get_local_ticket_status(ticket_id, session_id=session_id)
    validate_session_id(session_id)
    ticket = _dynamodb_get(ticket_id)
    if ticket.get("session_id", "default") != session_id:
        return {"error": "Ticket not found"}
    return ticket


def _dynamodb_put(ticket: dict) -> dict:
    """Production path - persists the ticket in DynamoDB (see infra/template.yaml)."""
    import boto3
    from botocore.exceptions import ClientError

    table_name = os.environ.get("TICKETS_TABLE", "agentic-rag-tickets")
    table = boto3.resource("dynamodb").Table(table_name)
    try:
        table.put_item(Item=ticket, ConditionExpression="attribute_not_exists(ticket_id)")
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        previous = _dynamodb_get(ticket["ticket_id"])
        fields = ("session_id", "issue_type", "description", "priority")
        if any(previous.get(field) != ticket[field] for field in fields):
            raise ValueError("Idempotency key already belongs to a different operation.") from exc
        return previous
    return ticket


def _dynamodb_get(ticket_id: str) -> dict:
    import boto3
    table_name = os.environ.get("TICKETS_TABLE", "agentic-rag-tickets")
    table = boto3.resource("dynamodb").Table(table_name)
    response = table.get_item(Key={"ticket_id": ticket_id}, ConsistentRead=True)
    return response.get("Item", {"error": "Ticket not found"})


def lambda_handler(event, context):
    """
    AWS Lambda entry point (referenced in infra/template.yaml as
    ticket_server.lambda_handler). Invoked directly by the Orchestrator
    Lambda as an MCP-style tool call.
    Expects event: {"action": "create"|"get", ...params}
    """
    action = event.get("action")
    if action == "create":
        if event.get("confirmed") is not True:
            return {
                "statusCode": 403,
                "body": json.dumps(
                    {"error": "Explicit human approval is required to create a ticket."}
                ),
            }
        result = create_ticket(
            issue_type=event.get("issue_type", "general_request"),
            description=event.get("description", ""),
            priority=event.get("priority", "Medium"),
            confirmed=True,
            idempotency_key=event.get("idempotency_key"),
            session_id=event.get("session_id", "default"),
        )
    elif action == "get":
        result = get_ticket_status(
            event.get("ticket_id", ""), session_id=event.get("session_id", "default")
        )
    else:
        result = {"error": f"Unknown action '{action}'"}
    return {"statusCode": 200, "body": json.dumps(result)}


if __name__ == "__main__":
    t = create_ticket(
        "password_reset",
        "User's automated reset failed 3 times",
        priority="High",
        confirmed=True,
    )
    print("Created:", t)
    print("Lookup:", get_ticket_status(t["ticket_id"]))
