"""
Action Agent
=============
Goal: Handle requests that require actually DOING something (not just
answering a question) by calling MCP tools. This agent decides which
tool to call and with what parameters.
"""

import sys
import os
sys.path.append(os.path.join(os.path.dirname(__file__), "..", "mcp_servers"))
from ticket_server import create_ticket
from status_server import check_system_status


class ActionAgent:
    def handle(self, query: str) -> dict:
        q = query.lower()

        # simple intent routing - in production this would be an LLM
        # function-calling decision over the MCP tool schemas
        if "vpn" in q or "status" in q:
            status = check_system_status("VPN")
            if status["status"] != "Healthy":
                ticket = create_ticket("vpn_failure", query, priority="High")
                return {
                    "agent": "ActionAgent",
                    "tool_calls": ["check_system_status", "create_ticket"],
                    "answer": f"VPN system status: {status['status']}. I've created ticket {ticket['ticket_id']} for you.",
                }
            return {
                "agent": "ActionAgent",
                "tool_calls": ["check_system_status"],
                "answer": f"VPN is currently {status['status']}. If your connection is still failing, let me know and I'll raise a ticket.",
            }

        # default: treat as a ticket-worthy request
        priority = "High" if any(k in q for k in ["broken", "urgent", "asap"]) else "Medium"
        ticket = create_ticket("general_request", query, priority=priority)
        return {
            "agent": "ActionAgent",
            "tool_calls": ["create_ticket"],
            "answer": f"I've created ticket {ticket['ticket_id']} (priority: {priority}) for your request.",
        }
