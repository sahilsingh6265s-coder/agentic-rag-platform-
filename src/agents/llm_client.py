"""
LLM Client Abstraction
========================
Goal: Every agent needs to call an LLM to reason/decide/generate text.
Rather than hardcoding an API call inside every agent, we centralize it
here behind one function: `call_llm(prompt)`.

LOCAL_MODE=True uses simple rule-based logic so the whole system runs
and is demoable with zero API keys / zero cost. Setting LOCAL_MODE=False
switches every agent to real Amazon Bedrock calls (e.g., Claude on
Bedrock) with no changes needed anywhere else in the codebase.
"""

import os

LOCAL_MODE = os.environ.get("LOCAL_MODE", "true").lower() == "true"


def call_llm(prompt: str, system: str = "") -> str:
    if LOCAL_MODE:
        return _mock_llm(prompt, system)
    return _bedrock_llm(prompt, system)


def _mock_llm(prompt: str, system: str) -> str:
    """
    Deterministic rule-based stand-in for an LLM, used only in local/demo
    mode so the pipeline is fully runnable without AWS credentials.
    """
    p = prompt.lower()
    if "classify" in system.lower():
        # Phrases implying the user wants something DONE right now.
        action_phrases = [
            "reset my", "reset password", "create a ticket", "raise a ticket",
            "replace my", "fix my", "is broken", "need a replacement",
            "keeps failing", "check what's going on", "keeps failing", "urgent",
        ]
        # Phrases implying the user is asking ABOUT a policy (knowledge, not action).
        knowledge_phrases = ["how often", "what is", "what hardware", "policy", "how do i", "how long"]

        if any(k in p for k in knowledge_phrases):
            return "KNOWLEDGE"
        if any(k in p for k in action_phrases):
            return "ACTION"
        return "KNOWLEDGE"

    # Knowledge-answer path: extract the context the RetrieverAgent passed
    # in and return the most relevant sentence(s) as a clean, readable
    # answer - instead of exposing the raw prompt/context wrapper text.
    # This is what a demo LLM call is standing in for; the real Bedrock
    # call replaces this whole block with an actual generated answer.
    if "context:" in p:
        context_block = prompt.split("Context:", 1)[-1] if "Context:" in prompt else prompt.split("context:", 1)[-1]
        context_text = context_block.split("Question:")[0].strip()
        candidate_chunks = context_text.split("\n\n")

        # skip markdown title-only chunks (e.g. "[file.md] # Password Reset Policy")
        # and pick the first chunk that actually contains a real sentence.
        best = None
        for chunk in candidate_chunks:
            clean = chunk.split("]", 1)[-1].strip() if chunk.startswith("[") else chunk.strip()
            if clean and not clean.startswith("#"):
                best = clean
                break

        return best or (candidate_chunks[0].split("]", 1)[-1].strip() if candidate_chunks else "")

    return f"[mock response for prompt: {prompt[:60]}...]"


def _bedrock_llm(prompt: str, system: str) -> str:
    """Production path — real Amazon Bedrock call (e.g. Anthropic Claude on Bedrock)."""
    import boto3
    import json

    client = boto3.client("bedrock-runtime", region_name=os.environ.get("AWS_REGION", "ap-south-1"))
    body = {
        "anthropic_version": "bedrock-2023-05-31",
        "max_tokens": 1000,
        "system": system,
        "messages": [{"role": "user", "content": prompt}],
    }
    response = client.invoke_model(
        modelId="anthropic.claude-3-5-sonnet-20241022-v2:0",
        body=json.dumps(body),
    )
    result = json.loads(response["body"].read())
    return result["content"][0]["text"]
