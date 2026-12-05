"""
Orchestrator Agent
====================
Goal: This is the entry point and "decision maker" of the whole system.
It classifies each incoming query as either:
  - KNOWLEDGE  -> route to RetrieverAgent (RAG)
  - ACTION     -> route to ActionAgent (MCP tools)
Then hands off to a SummarizerAgent to produce the final clean response.

This routing pattern is the core of any real multi-agent system: one
coordinator, several specialists, each with a narrow responsibility.
"""

import os
from llm_client import call_llm
from retriever_agent import RetrieverAgent
from action_agent import ActionAgent

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")


class Orchestrator:
    def __init__(self):
        self.retriever_agent = RetrieverAgent(data_dir=DATA_DIR)
        self.action_agent = ActionAgent()

    def classify(self, query: str) -> str:
        return call_llm(query, system="classify this query as ACTION or KNOWLEDGE")

    def route(self, query: str, confirmation: bool = False) -> dict:
        intent = self.classify(query)

        if intent == "ACTION":
            result = self.action_agent.handle(
                query, confirmed=confirmation is True
            )
        else:
            result = self.retriever_agent.handle(query)

        result["intent"] = intent
        result["query"] = query
        return result

    def summarize(self, result: dict) -> str:
        """Final pass to produce a clean, user-facing response."""
        header = f"[{result['intent']} | handled by {result['agent']}]"
        sources_line = f"\nSources: {', '.join(result['sources'])}" if result.get("sources") else ""
        return f"{header}\n{result['answer']}{sources_line}"


if __name__ == "__main__":
    orchestrator = Orchestrator()

    test_queries = [
        "How often do I need to reset my password?",
        "My VPN keeps failing, can you check what's going on?",
        "My laptop screen is broken, I need a replacement urgently",
        "What hardware do new employees get?",
    ]

    for q in test_queries:
        print("=" * 70)
        print("USER:", q)
        result = orchestrator.route(q)
        print(orchestrator.summarize(result))
