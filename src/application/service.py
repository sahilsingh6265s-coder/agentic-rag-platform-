"""Local application services for Streamlit and other trusted interfaces."""

from collections import Counter
from contextlib import closing, contextmanager
import csv
from datetime import datetime, timezone
from functools import partial
from io import StringIO
import os
from pathlib import Path
import sqlite3
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
AGENTS = str(ROOT / "src" / "agents")
if AGENTS not in sys.path:
    sys.path.insert(0, AGENTS)

from langgraph_workflow import LangGraphWorkflow
from llm_client import call_llm
from mcp_tool_client import execute_mcp_tool
from ticket_store import PRIORITIES, STATUSES, TicketStore
from workflow_tools import SUPPORTED_SYSTEM_NAMES, validate_tool_call

PROVIDERS = ("mock", "groq")
RETRIEVAL_MODES = ("tfidf", "semantic", "hybrid")
TICKET_FIELDS = (
    "ticket_id", "description", "issue_type", "status", "priority", "created_at",
    "updated_at", "resolution_details",
)


class WorkspaceError(ValueError):
    """A safe, actionable error for the local client."""


def groq_available() -> bool:
    key = os.environ.get("GROQ_API_KEY", "").strip()
    return bool(key and key != "replace-with-your-groq-api-key")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ApplicationService:
    def __init__(self, registry_path=None, checkpoint_path=None, *, ticket_path=None, defaults=None):
        self.registry = Path(
            registry_path or os.environ.get("WEB_WORKSPACE_DB", ROOT / ".agent_state" / "web-workspaces.sqlite")
        ).expanduser().resolve()
        checkpoint_path = checkpoint_path or os.environ.get(
            "LANGGRAPH_CHECKPOINT_PATH", ROOT / ".agent_state" / "checkpoints.sqlite"
        )
        self.checkpoint_path = str(Path(checkpoint_path).expanduser().resolve())
        self.ticket_path = ticket_path
        self.defaults = defaults
        self.registry.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS web_workspaces (
                    session_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    provider TEXT NOT NULL CHECK(provider IN ('mock', 'groq')),
                    retrieval_mode TEXT NOT NULL CHECK(retrieval_mode IN ('tfidf', 'semantic', 'hybrid')),
                    selected_at TEXT NOT NULL
                )
            """)
            if not db.execute("SELECT 1 FROM web_workspaces LIMIT 1").fetchone():
                db.execute("BEGIN IMMEDIATE")
                if not db.execute("SELECT 1 FROM web_workspaces LIMIT 1").fetchone():
                    self._insert(db, "Support workspace")

    @contextmanager
    def _connection(self, *, locked=False):
        with closing(sqlite3.connect(self.registry, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            with db:
                if locked:
                    db.execute("BEGIN IMMEDIATE")
                yield db

    def _insert(self, db, name):
        provider, mode = self.defaults or (
            os.environ.get("WEB_DEFAULT_PROVIDER", "mock"),
            os.environ.get("WEB_DEFAULT_RETRIEVAL_MODE", "hybrid"),
        )
        if provider not in PROVIDERS or mode not in RETRIEVAL_MODES:
            raise WorkspaceError("Web provider or retrieval defaults are invalid.")
        if provider == "groq" and not groq_available():
            provider = "mock"
        session_id = f"web-{uuid4().hex}"
        db.execute(
            "INSERT INTO web_workspaces VALUES (?, ?, ?, ?, ?)", (session_id, name, provider, mode, _now())
        )
        return session_id

    @staticmethod
    def _workspace(db, session_id):
        row = db.execute("SELECT * FROM web_workspaces WHERE session_id = ?", (session_id,)).fetchone()
        if row is None:
            raise WorkspaceError("Select an existing local workspace.")
        return dict(row)

    def workspaces(self):
        with self._connection() as db:
            return [
                dict(row) for row in db.execute("SELECT * FROM web_workspaces ORDER BY selected_at DESC, name")
            ]

    def create_workspace(self, name: str) -> str:
        name = name.strip()
        if not name or len(name) > 60:
            raise WorkspaceError("Enter a workspace name of 1–60 characters.")
        try:
            with self._connection(locked=True) as db:
                return self._insert(db, name)
        except sqlite3.IntegrityError as exc:
            raise WorkspaceError("A workspace with that name already exists.") from exc

    def select_workspace(self, session_id):
        with self._connection(locked=True) as db:
            self._workspace(db, session_id)
            db.execute("UPDATE web_workspaces SET selected_at = ? WHERE session_id = ?", (_now(), session_id))

    @staticmethod
    def _config(session_id):
        return {"configurable": {"thread_id": session_id}}

    @contextmanager
    def _workflow(self, workspace):
        workflow = LangGraphWorkflow(
            checkpoint_path=self.checkpoint_path,
            ticket_path=self.ticket_path,
            tool_transport="mcp",
            model_call=partial(call_llm, provider=workspace["provider"]),
            tool_executor=partial(execute_mcp_tool, ticket_path=self.ticket_path, knowledge_settings={
                "LLM_PROVIDER": workspace["provider"], "RETRIEVAL_MODE": workspace["retrieval_mode"],
            }),
        )
        try:
            yield workflow
        finally:
            workflow.close()

    def configure(self, session_id, provider, retrieval_mode):
        if provider not in PROVIDERS or retrieval_mode not in RETRIEVAL_MODES:
            raise WorkspaceError("Select a supported provider and retrieval mode.")
        if provider == "groq" and not groq_available():
            raise WorkspaceError("Configure GROQ_API_KEY on the server before selecting Groq.")
        with self._connection(locked=True) as db:
            workspace = self._workspace(db, session_id)
            with self._workflow(workspace) as workflow:
                if workflow.graph.get_state(self._config(session_id)).next:
                    raise WorkspaceError("Finish the current request before changing its configuration.")
            db.execute(
                "UPDATE web_workspaces SET provider = ?, retrieval_mode = ? WHERE session_id = ?",
                (provider, retrieval_mode, session_id),
            )

    def workspace(self, session_id):
        with self._connection() as db:
            return self._workspace(db, session_id)

    @staticmethod
    def _approval(snapshot):
        for item in snapshot.interrupts:
            value = item.value
            if isinstance(value, dict) and value.get("type") == "human_approval_required":
                return {
                    **{key: value[key] for key in ("tool", "arguments", "action_id", "message")},
                    "query": snapshot.values.get("query", ""),
                }
        return None

    def chat(self, session_id, *, history_limit=30):
        workspace = self.workspace(session_id)
        config = self._config(session_id)
        with self._workflow(workspace) as workflow:
            active = workflow.graph.get_state(config)
            pending = self._approval(active)
            turns = []
            seen_runs = set()
            for snapshot in workflow.graph.get_state_history(config):
                state = snapshot.values
                run_id = state.get("run_id")
                if not run_id or run_id in seen_runs or snapshot.next:
                    continue
                trace = [event for event in state.get("trace", []) if event.get("run_id") == run_id]
                if not trace or trace[-1].get("agent") not in {
                    "VerificationAgent", "ClarificationAgent", "ConversationSummary"
                }:
                    continue
                seen_runs.add(run_id)
                citations = {}
                for item in state.get("task_results", []):
                    for citation in (item.get("result") or {}).get("citations", []):
                        if isinstance(citation, dict) and citation.get("citation"):
                            citations[citation["citation"]] = {
                                key: citation.get(key) for key in ("citation", "source", "page", "section", "excerpt")
                            }
                turns.append({
                    "query": state.get("query", ""), "answer": state.get("answer", ""),
                    "citations": list(citations.values()), "trace": [{
                        key: event.get(key) for key in ("agent", "selected_tools", "tool_outcome", "latency_ms")
                    } for event in trace],
                })
                if len(turns) >= history_limit:
                    break
        return {"turns": turns[::-1], "pending": pending, "interrupted": bool(active.next and not pending)}

    def send(self, session_id, query):
        with self._connection(locked=True) as db:
            workspace = self._workspace(db, session_id)
            if workspace["provider"] == "groq" and not groq_available():
                raise WorkspaceError("Configure GROQ_API_KEY on the server or choose Mock.")
            with self._workflow(workspace) as workflow:
                workflow.run(query, session_id=session_id)

    def decide(self, session_id, action_id, approved):
        if type(approved) is not bool:
            raise WorkspaceError("Choose Approve or Reject.")
        # Serialize checks and resumption across reruns, tabs and server processes.
        with self._connection(locked=True) as db:
            workspace = self._workspace(db, session_id)
            with self._workflow(workspace) as workflow:
                pending = self._approval(workflow.graph.get_state(self._config(session_id)))
                if not pending or pending["action_id"] != action_id:
                    raise WorkspaceError("This approval request has already changed. Refresh its status.")
                return workflow.run(None, session_id=session_id, confirmation=approved)

    def recover(self, session_id):
        with self._connection(locked=True) as db:
            with self._workflow(self._workspace(db, session_id)) as workflow:
                workflow.resume_pending(session_id)

    def request_ticket_action(self, session_id, tool, arguments):
        if tool not in {"create_ticket", "update_ticket", "escalate_ticket"}:
            raise WorkspaceError("Select a supported ticket action.")
        values = validate_tool_call(tool, arguments)
        with self._connection(locked=True) as db:
            workspace = self._workspace(db, session_id)
            if "ticket_id" in values and "error" in self.ticket(session_id, values["ticket_id"]):
                raise WorkspaceError("Ticket not found in this workspace.")
            with self._workflow(workspace) as workflow:
                workflow.request_action(tool, values, session_id=session_id)

    def operations(self, session_id):
        self.workspace(session_id)
        records = TicketStore(self.ticket_path).records(session_id)
        return {
            "records": records,
            "status": dict(Counter(record["status"] for record in records)),
            "priority": dict(Counter(record["priority"] for record in records)),
            "categories": dict(Counter(record["issue_type"] for record in records)),
            "created_by_day": dict(sorted(Counter(record["created_at"][:10] for record in records).items())),
        }

    def ticket(self, session_id, ticket_id):
        self.workspace(session_id)
        values = validate_tool_call("ticket_status", {"ticket_id": ticket_id})
        return TicketStore(self.ticket_path).get(session_id, values["ticket_id"])

    def service_health(self, session_id):
        self.workspace(session_id)
        return [
            execute_mcp_tool("system_health", {"system_name": name}, session_id=session_id,
                             ticket_path=self.ticket_path)
            for name in sorted(SUPPORTED_SYSTEM_NAMES)
        ]

    def export_tickets(self, session_id, ticket_ids):
        self.workspace(session_id)
        selected = set(ticket_ids)
        output = StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=TICKET_FIELDS)
        writer.writeheader()
        for row in TicketStore(self.ticket_path).records(session_id):
            if row["ticket_id"] in selected:
                writer.writerow({key: _csv_cell(row.get(key, "")) for key in TICKET_FIELDS})
        return output.getvalue()


def _csv_cell(value: str) -> str:
    # Prevent descriptions and resolution notes from becoming spreadsheet formulas.
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value
