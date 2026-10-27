"""
Retriever Agent
================
Goal: Handle knowledge/factual questions by grounding the answer in
actual company documents via RAG, instead of letting the LLM guess
(which causes hallucination).
"""

import sys
import os
sys.path.append(os.path.join(os.path.dirname(__file__), "..", "rag"))
from retriever import Retriever
from llm_client import call_llm


class RetrieverAgent:
    def __init__(self, data_dir: str):
        self.retriever = Retriever(data_dir=data_dir)

    def handle(self, query: str) -> dict:
        chunks = self.retriever.retrieve(query, top_k=3)

        if not chunks:
            return {
                "agent": "RetrieverAgent",
                "answer": "I couldn't find anything relevant in the knowledge base for that question.",
                "sources": [],
            }

        context = "\n\n".join(f"[{c.source}] {c.text}" for c in chunks)
        prompt = f"Answer the user's question using ONLY this context:\n\n{context}\n\nQuestion: {query}"
        answer = call_llm(prompt, system="You are a helpful IT support assistant. Be concise.")

        return {
            "agent": "RetrieverAgent",
            "answer": answer,
            "sources": list({c.source for c in chunks}),
            "raw_context": context,
        }
