"""Transactional, session-scoped storage for local support tickets."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

PRIORITIES = ("Low", "Medium", "High")
STATUSES = ("Open", "In Progress", "Escalated", "Resolved", "Closed")
DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / ".agent_state" / "tickets.sqlite"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    issue_type TEXT NOT NULL,
    description TEXT NOT NULL,
    priority TEXT NOT NULL CHECK (priority IN ('Low', 'Medium', 'High')),
    status TEXT NOT NULL CHECK (status IN ('Open', 'In Progress', 'Escalated', 'Resolved', 'Closed')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    resolution_details TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS tickets_session ON tickets (session_id, updated_at, ticket_id);
CREATE TABLE IF NOT EXISTS ticket_audit (
    event_id INTEGER PRIMARY KEY,
    ticket_id TEXT NOT NULL REFERENCES tickets(ticket_id),
    event TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    details TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ticket_audit_ticket ON ticket_audit (ticket_id, event_id);
CREATE TABLE IF NOT EXISTS ticket_operations (
    session_id TEXT NOT NULL,
    operation_key TEXT NOT NULL,
    request TEXT NOT NULL,
    response TEXT NOT NULL,
    PRIMARY KEY (session_id, operation_key)
);
"""


def validate_session_id(session_id: str) -> None:
    if not isinstance(session_id, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", session_id):
        raise ValueError("session_id must be 1-128 safe identifier characters.")


class TicketStore:
    def __init__(self, path=None):
        configured = path if path is not None else os.environ.get("TICKET_DB_PATH", DEFAULT_DB_PATH)
        self.path = Path(configured).expanduser().resolve()

    @contextmanager
    def _transaction(self, *, write=False):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.executescript(_SCHEMA)
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            with connection:
                yield connection
        finally:
            connection.close()

    @staticmethod
    def _find(connection, session_id, ticket_id):
        row = connection.execute(
            "SELECT * FROM tickets WHERE ticket_id = ? AND session_id = ?",
            (ticket_id, session_id),
        ).fetchone()
        return dict(row) if row is not None else None

    def get(self, session_id: str, ticket_id: str) -> dict:
        validate_session_id(session_id)
        with self._transaction() as connection:
            ticket = self._find(connection, session_id, ticket_id)
            if ticket is None:
                return {"error": "Ticket not found"}
            history = connection.execute(
                """
                SELECT event_id, event, occurred_at, details FROM ticket_audit
                WHERE ticket_id = ? ORDER BY event_id
                """,
                (ticket_id,),
            )
            ticket["audit_history"] = [
                {**dict(event), "details": json.loads(event["details"])} for event in history
            ]
            return ticket

    def list(self, session_id: str, status: str | None, limit: int, offset: int) -> dict:
        validate_session_id(session_id)
        with self._transaction() as connection:
            rows = connection.execute(
                """
                SELECT * FROM tickets WHERE session_id = ? AND (? IS NULL OR status = ?)
                ORDER BY updated_at DESC, ticket_id DESC LIMIT ? OFFSET ?
                """,
                (session_id, status, status, limit + 1, offset),
            ).fetchall()
            return {
                "tickets": [dict(row) for row in rows[:limit]],
                "next_offset": offset + limit if len(rows) > limit else None,
            }

    def analytics(self, session_id: str) -> dict:
        validate_session_id(session_id)
        result = {
            "total": 0,
            "by_status": dict.fromkeys(STATUSES, 0),
            "by_priority": dict.fromkeys(PRIORITIES, 0),
            "by_issue_type": {},
        }
        with self._transaction() as connection:
            counts = connection.execute(
                """
                SELECT status, priority, issue_type, COUNT(*) AS count FROM tickets
                WHERE session_id = ? GROUP BY status, priority, issue_type
                """,
                (session_id,),
            )
            for row in counts:
                count = row["count"]
                result["total"] += count
                result["by_status"][row["status"]] += count
                result["by_priority"][row["priority"]] += count
                categories = result["by_issue_type"]
                categories[row["issue_type"]] = categories.get(row["issue_type"], 0) + count
        return result

    def records(self, session_id: str) -> list[dict]:
        """Read a consistent snapshot for the owning session's dashboard and export."""
        validate_session_id(session_id)
        with self._transaction() as connection:
            return [
                dict(row) for row in connection.execute(
                    "SELECT * FROM tickets WHERE session_id = ? ORDER BY updated_at DESC, ticket_id DESC",
                    (session_id,),
                )
            ]

    def conversation_tickets(self, session_id: str) -> list[dict]:
        """Read current tickets and their creation descriptions without writing."""
        validate_session_id(session_id)
        try:
            connection = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=5)
        except sqlite3.OperationalError:
            if not self.path.exists():
                return []
            raise
        with closing(connection):
            connection.row_factory = sqlite3.Row
            tickets = connection.execute(
                """
                SELECT t.ticket_id, t.status, t.description, (
                    SELECT a.details FROM ticket_audit AS a
                    WHERE a.ticket_id = t.ticket_id AND a.event = 'create_ticket'
                    ORDER BY a.event_id LIMIT 1
                ) AS creation
                FROM tickets AS t WHERE t.session_id = ?
                ORDER BY t.created_at, t.ticket_id
                """,
                (session_id,),
            )
            return [
                {
                    "ticket_id": ticket["ticket_id"],
                    "status": ticket["status"],
                    "original_description": (
                        json.loads(ticket["creation"])["after"]["description"]
                        if ticket["creation"] else ticket["description"]
                    ),
                }
                for ticket in tickets
            ]

    def mutate(self, action: str, session_id: str, arguments: dict, operation_key: str) -> dict:
        validate_session_id(session_id)
        if action not in {"create_ticket", "update_ticket", "escalate_ticket"}:
            raise ValueError("Unsupported ticket mutation.")
        if not isinstance(operation_key, str) or not 1 <= len(operation_key) <= 200:
            raise ValueError("A valid idempotency key is required.")
        request = json.dumps([action, arguments], sort_keys=True)

        with self._transaction(write=True) as connection:
            previous = connection.execute(
                """
                SELECT request, response FROM ticket_operations
                WHERE session_id = ? AND operation_key = ?
                """,
                (session_id, operation_key),
            ).fetchone()
            if previous is not None:
                if previous["request"] != request:
                    raise ValueError("Idempotency key already belongs to a different operation.")
                return json.loads(previous["response"])

            now = datetime.now(timezone.utc).isoformat()
            if action == "create_ticket":
                ticket_id = f"TCK-{uuid4().hex.upper()}"
                before = None
                connection.execute(
                    """
                    INSERT INTO tickets
                        (ticket_id, session_id, issue_type, description, priority,
                         status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, 'Open', ?, ?)
                    """,
                    (ticket_id, session_id, arguments["issue_type"], arguments["description"],
                     arguments["priority"], now, now),
                )
            else:
                ticket_id = arguments["ticket_id"]
                before = self._find(connection, session_id, ticket_id)
                if before is None:
                    return {"error": "Ticket not found"}
                if action == "escalate_ticket" and before["status"] in {"Resolved", "Closed"}:
                    return {"error": "Reopen the ticket before escalating it"}
                updated = {**before, **arguments, "updated_at": now}
                if action == "escalate_ticket":
                    updated.update(status="Escalated", priority="High")
                connection.execute(
                    """
                    UPDATE tickets SET issue_type = :issue_type, description = :description,
                        priority = :priority, status = :status, updated_at = :updated_at,
                        resolution_details = :resolution_details
                    WHERE ticket_id = :ticket_id AND session_id = :session_id
                    """,
                    updated,
                )

            ticket = self._find(connection, session_id, ticket_id)
            details = {"before": before, "after": ticket}
            if action == "escalate_ticket":
                details["reason"] = arguments["reason"]
            connection.execute(
                "INSERT INTO ticket_audit (ticket_id, event, occurred_at, details) VALUES (?, ?, ?, ?)",
                (ticket_id, action, now, json.dumps(details)),
            )
            connection.execute(
                "INSERT INTO ticket_operations VALUES (?, ?, ?, ?)",
                (session_id, operation_key, request, json.dumps(ticket)),
            )
            return ticket
