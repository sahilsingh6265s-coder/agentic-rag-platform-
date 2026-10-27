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
from orchestrator import Orchestrator


def print_banner():
    print("=" * 60)
    print("  IT Support Assistant (type 'quit' or 'exit' to stop)")
    print("=" * 60)
    print("Try asking things like:")
    print("  - How often do I need to reset my password?")
    print("  - My VPN keeps failing, can you check it?")
    print("  - My laptop screen is broken, I need a replacement")
    print("-" * 60)


def main():
    print("Starting up... (loading knowledge base)")
    orchestrator = Orchestrator()
    print_banner()

    while True:
        try:
            query = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye!")
            break

        if not query:
            continue
        if query.lower() in ("quit", "exit", "bye"):
            print("Goodbye!")
            break

        result = orchestrator.route(query)
        print(f"\nAssistant: {result['answer']}")

        if result.get("sources"):
            print(f"(Source: {', '.join(result['sources'])})")


if __name__ == "__main__":
    main()
