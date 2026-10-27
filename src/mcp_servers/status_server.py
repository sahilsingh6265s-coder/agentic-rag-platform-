"""
System Status MCP Server
==========================
Goal: A second callable tool — lets the agent check if a system (VPN,
HR portal, etc.) is actually down before creating a ticket. This shows
multi-tool agentic behavior: the agent can check status AND create
tickets, choosing the right tool for the situation.
"""

import json

TOOL_SCHEMA = {
    "name": "check_system_status",
    "description": "Checks whether a given internal system is currently healthy or degraded.",
    "parameters": {"system_name": "string (e.g. 'VPN', 'HR Portal', 'Email')"},
}

# simulated status board for demo purposes
_STATUS_BOARD = {
    "VPN": "Healthy",
    "HR Portal": "Healthy",
    "Email": "Degraded - investigating",
    "Asset Management System": "Healthy",
}


def check_system_status(system_name: str) -> dict:
    status = _STATUS_BOARD.get(system_name, "Unknown system")
    return {"system": system_name, "status": status}


def lambda_handler(event, context):
    """
    AWS Lambda entry point (referenced in infra/template.yaml as
    status_server.lambda_handler). Called by the Orchestrator Lambda
    as an MCP-style tool call.
    Expects event: {"system_name": "VPN"}
    """
    result = check_system_status(event.get("system_name", ""))
    return {"statusCode": 200, "body": json.dumps(result)}


if __name__ == "__main__":
    print(check_system_status("VPN"))
    print(check_system_status("Email"))
