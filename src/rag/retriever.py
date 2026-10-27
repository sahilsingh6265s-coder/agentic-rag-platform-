"""
RAG Retrieval Engine
=====================
Goal: Chunk documents, embed them, and retrieve the most relevant chunks
for a given query.

Design note (important for interviews):
This module exposes a single interface `Retriever.retrieve(query)`.
Locally, it's backed by TF-IDF (no external API needed, runs anywhere).
In production, `BedrockRetriever` swaps in Amazon Bedrock Knowledge Bases
(managed embeddings + OpenSearch Serverless vector store) with zero
changes to any code that calls `retrieve()`. This is a clean example of
programming to an interface, not an implementation.
"""

import os
import glob
from dataclasses import dataclass
from typing import List
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity


@dataclass
class Chunk:
    text: str
    source: str
    chunk_id: int


def load_and_chunk_documents(data_dir: str, chunk_size: int = 400) -> List[Chunk]:
    """
    Goal: Break documents into smaller overlapping-free chunks so retrieval
    can return precise, relevant snippets instead of whole documents.
    """
    chunks = []
    chunk_id = 0
    for filepath in sorted(glob.glob(os.path.join(data_dir, "*.md"))):
        with open(filepath, "r", encoding="utf-8") as f:
            text = f.read()
        # simple paragraph-based chunking (good enough for policy docs)
        paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
        for para in paragraphs:
            chunks.append(Chunk(text=para, source=os.path.basename(filepath), chunk_id=chunk_id))
            chunk_id += 1
    return chunks


class Retriever:
    """Local retriever using TF-IDF. Swap for BedrockRetriever in production."""

    def __init__(self, data_dir: str):
        self.chunks = load_and_chunk_documents(data_dir)
        self.corpus = [c.text for c in self.chunks]
        self.vectorizer = TfidfVectorizer(stop_words="english")
        self.matrix = self.vectorizer.fit_transform(self.corpus)

    def retrieve(self, query: str, top_k: int = 3) -> List[Chunk]:
        query_vec = self.vectorizer.transform([query])
        scores = cosine_similarity(query_vec, self.matrix)[0]
        ranked_idx = scores.argsort()[::-1][:top_k]
        return [self.chunks[i] for i in ranked_idx if scores[i] > 0]


class BedrockRetriever:
    """
    Production retriever stub — swaps in Amazon Bedrock Knowledge Bases.
    Not implemented here since it requires live AWS credentials, but this
    is exactly what you'd describe in an interview as the "cloud version"
    of the same interface.
    """

    def __init__(self, knowledge_base_id: str, region: str = "ap-south-1"):
        import boto3
        self.kb_id = knowledge_base_id
        self.client = boto3.client("bedrock-agent-runtime", region_name=region)

    def retrieve(self, query: str, top_k: int = 3):
        response = self.client.retrieve(
            knowledgeBaseId=self.kb_id,
            retrievalQuery={"text": query},
            retrievalConfiguration={"vectorSearchConfiguration": {"numberOfResults": top_k}},
        )
        return response["retrievalResults"]


if __name__ == "__main__":
    retriever = Retriever(data_dir="../../data")
    results = retriever.retrieve("how do I reset my password")
    for r in results:
        print(f"[{r.source}] {r.text[:100]}...")
