"""
Ticket MCP Server
==================
Goal: This is the piece that makes the system "agentic" rather than just
"conversational." It exposes real, callable tools (create a ticket, check
ticket status) that an agent can invoke to actually DO something, not
just talk about it.

This follows the MCP (Model Context Protocol) pattern: tools are exposed
with a name, a description, and a schema, so any MCP-compatible agent
can discover and call them. Here we implement it as a simple in-memory
Python service. In production this would run as its own microservice
(e.g., a Lambda function behind API Gateway) registered as a real MCP
server that Bedrock Agents or any MCP client can connect to.
"""

import os
import json
import uuid
from datetime import datetime

# in-memory "database" for local/demo purposes.
# In production (Lambda), this is bypassed - see _save/_load below.
_TICKETS = {}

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


def create_ticket(issue_type: str, description: str, priority: str = "Medium") -> dict:
    ticket_id = f"TCK-{uuid.uuid4().hex[:8].upper()}"
    ticket = {
        "ticket_id": ticket_id,
        "issue_type": issue_type,
        "description": description,
        "priority": priority,
        "status": "Open",
        "created_at": datetime.utcnow().isoformat(),
    }
    if LOCAL_MODE:
        _TICKETS[ticket_id] = ticket
    else:
        _dynamodb_put(ticket)
    return ticket


def get_ticket_status(ticket_id: str) -> dict:
    if LOCAL_MODE:
        return _TICKETS.get(ticket_id, {"error": "Ticket not found"})
    return _dynamodb_get(ticket_id)


def _dynamodb_put(ticket: dict) -> None:
    """Production path - persists the ticket in DynamoDB (see infra/template.yaml)."""
    import boto3
    table_name = os.environ.get("TICKETS_TABLE", "agentic-rag-tickets")
    table = boto3.resource("dynamodb").Table(table_name)
    table.put_item(Item=ticket)


def _dynamodb_get(ticket_id: str) -> dict:
    import boto3
    table_name = os.environ.get("TICKETS_TABLE", "agentic-rag-tickets")
    table = boto3.resource("dynamodb").Table(table_name)
    response = table.get_item(Key={"ticket_id": ticket_id})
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
        result = create_ticket(
            issue_type=event.get("issue_type", "general_request"),
            description=event.get("description", ""),
            priority=event.get("priority", "Medium"),
        )
    elif action == "get":
        result = get_ticket_status(event.get("ticket_id", ""))
    else:
        result = {"error": f"Unknown action '{action}'"}
    return {"statusCode": 200, "body": json.dumps(result)}


if __name__ == "__main__":
    t = create_ticket("password_reset", "User's automated reset failed 3 times", priority="High")
    print("Created:", t)
    print("Lookup:", get_ticket_status(t["ticket_id"]))
