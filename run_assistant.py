"""
Interactive Assistant CLI
============================
Goal: This is the actual "product" a domain expert or end user interacts
with. Everything else we built (RAG, agents, MCP tools) is invisible
machinery underneath. A user just types a question in plain English and
gets an answer or an action taken - no code, no editing files.

Run this with: python3 run_assistant.py
"""

import sys
import os

sys.path.append(os.path.join(os.path.dirname(__file__), "src", "agents"))
from langgraph_workflow import LangGraphWorkflow, create_orchestrator


def print_banner():
    print("=" * 60)
    print("  IT Support Assistant (type 'quit' or 'exit' to stop)")
    print("=" * 60)
    print("Try asking things like:")
    print("  - How often do I need to reset my password?")
    print("  - My VPN keeps failing, can you check it?")
    print("  - My laptop screen is broken, I need a replacement")
    print("-" * 60)


def _print_result(result):
    print(f"\nAssistant: {result['answer']}")
    if result.get("sources"):
        print(f"(Source: {', '.join(result['sources'])})")


def _confirm(prompt):
    while True:
        answer = input(prompt).strip().lower()
        if answer in {"yes", "y", "no", "n"}:
            return answer in {"yes", "y"}
        print("Please type yes or no.")


def _finish_workflow(orchestrator, session_id, result):
    while result.get("needs_confirmation"):
        print(f"\n{result['pending_action']['message']}")
        approved = _confirm("Approve this ticket change? Type yes or no: ")
        result = orchestrator.run(None, session_id=session_id, confirmation=approved)
    _print_result(result)


def _interactive(orchestrator, session_id):
    print_banner()
    if isinstance(orchestrator, LangGraphWorkflow):
        pending = orchestrator.resume_pending(session_id)
        if pending:
            _finish_workflow(orchestrator, session_id, pending)

    while True:
        query = input("\nYou: ").strip()
        if not query:
            continue
        if query.lower() in ("quit", "exit", "bye"):
            print("Goodbye!")
            break

        if isinstance(orchestrator, LangGraphWorkflow):
            _finish_workflow(orchestrator, session_id, orchestrator.run(query, session_id=session_id))
        else:
            result = orchestrator.route(query)
            if result.get("needs_confirmation"):
                approved = _confirm("\nCreate this ticket? Type yes or no: ")
                result = orchestrator.route(query, confirmation=approved)
            _print_result(result)


def main():
    print("Starting up... (loading knowledge base)")
    orchestrator = create_orchestrator()
    session_id = os.environ.get("AGENT_SESSION_ID") or "default"
    try:
        _interactive(orchestrator, session_id)
    except (EOFError, KeyboardInterrupt):
        print("\nGoodbye!")
    finally:
        if isinstance(orchestrator, LangGraphWorkflow):
            orchestrator.close()


if __name__ == "__main__":
    main()
