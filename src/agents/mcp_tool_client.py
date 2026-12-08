"""Invoke the local support tool server through the official MCP SDK."""

import math
import os
from pathlib import Path
import sys
from typing import Any

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import CallToolResult, PaginatedRequestParams

from workflow_tools import MUTATING_TOOLS, ToolValidationError, tool_call_digest, validate_tool_call
from ticket_store import TicketStore, validate_session_id

SERVER_SCRIPT = Path(__file__).resolve().parents[1] / "mcp_servers" / "support_mcp_server.py"
_KNOWLEDGE_ENV = {
    "LLM_PROVIDER", "GROQ_API_KEY", "LLM_TIMEOUT_SECONDS", "AWS_REGION",
    "AWS_DEFAULT_REGION", "AWS_PROFILE", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN", "AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE",
    "AWS_EC2_METADATA_DISABLED", "RETRIEVAL_MODE", "RAG_INDEX_DIR",
    "RAG_CHUNK_SIZE", "RAG_CHUNK_OVERLAP", "RAG_EMBEDDING_MODEL", "RAG_MIN_RELEVANCE_SCORE",
    "RAG_TFIDF_MIN_RELEVANCE_SCORE", "RAG_SEMANTIC_MIN_RELEVANCE_SCORE",
    "RAG_HYBRID_MIN_RELEVANCE_SCORE",
    "HF_HOME", "HF_HUB_CACHE", "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE",
    "OMP_NUM_THREADS", "MKL_NUM_THREADS", "TOKENIZERS_PARALLELISM",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
}


class MCPTimeoutError(RuntimeError):
    """The local tool deadline elapsed."""


def execute_mcp_tool(
    tool_name: str,
    arguments: Any,
    *,
    approved: bool = False,
    idempotency_key: str = "",
    session_id: str = "default",
    knowledge_settings: dict[str, str] | None = None,
    ticket_path: str | Path | None = None,
) -> dict:
    values = validate_tool_call(tool_name, arguments)
    validate_session_id(session_id)
    env = {"TICKET_DB_PATH": str(TicketStore(ticket_path).path), "SUPPORT_MCP_SESSION_ID": session_id}
    if tool_name == "knowledge_retrieval":
        env.update({key: os.environ[key] for key in _KNOWLEDGE_ENV if key in os.environ})
        if knowledge_settings:
            env.update({
                key: value for key, value in knowledge_settings.items()
                if key in {"LLM_PROVIDER", "RETRIEVAL_MODE"}
            })
    if tool_name in MUTATING_TOOLS:
        if approved is not True:
            raise ToolValidationError("Ticket changes require explicit human approval.", "approval_required")
        if not isinstance(idempotency_key, str) or not 1 <= len(idempotency_key) <= 200:
            raise ValueError("A valid idempotency key is required.")
        env["SUPPORT_MCP_APPROVED_CALL"] = tool_call_digest(tool_name, values)
        env["SUPPORT_MCP_OPERATION_KEY"] = idempotency_key

    timeout = float(os.environ.get("MCP_TIMEOUT_SECONDS", "90"))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("MCP_TIMEOUT_SECONDS must be a positive finite number.")
    server = StdioServerParameters(command=sys.executable, args=["-B", str(SERVER_SCRIPT)], env=env)
    try:
        return anyio.run(_call_tool, server, tool_name, values, timeout)
    except TimeoutError as exc:
        raise MCPTimeoutError(f"MCP tool {tool_name} timed out.") from exc
    except Exception as exc:
        raise RuntimeError(f"MCP tool {tool_name} failed.") from exc


async def _call_tool(server, tool_name, arguments, timeout):
    # One child per invocation isolates its session and approval. The SDK closes
    # stdin and reaps the child on success, transport failure, or cancellation.
    with anyio.fail_after(timeout):
        async with stdio_client(server) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                cursor = None
                seen = set()
                while True:
                    params = PaginatedRequestParams(cursor=cursor) if cursor else None
                    page = await session.list_tools(params=params)
                    if any(tool.name == tool_name for tool in page.tools):
                        break
                    cursor = page.next_cursor
                    if not cursor or cursor in seen:
                        raise RuntimeError(f"MCP server did not advertise {tool_name}.")
                    seen.add(cursor)
                result = await session.call_tool(tool_name, arguments)
                if (
                    not isinstance(result, CallToolResult)
                    or result.is_error
                    or not isinstance(result.structured_content, dict)
                ):
                    raise RuntimeError(f"MCP server did not return structured output for {tool_name}.")
                return result.structured_content
