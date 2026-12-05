"""
LLM Client Abstraction
========================
Goal: Every agent needs to call an LLM to reason/decide/generate text.
Rather than hardcoding an API call inside every agent, we centralize it
here behind one function: `call_llm(prompt)`.

LLM_PROVIDER selects the mock, Groq, or Amazon Bedrock implementation.
It is independent of LOCAL_MODE, which controls local action tooling.
"""

import os
import math
import json
import re
from contextvars import ContextVar

from dotenv import load_dotenv
from groq import APITimeoutError, Groq, GroqError
from grounding import CITATION, evidence_units

load_dotenv()

GROQ_MODEL = "openai/gpt-oss-120b"
GROQ_MAX_RETRIES = 2
_USAGE = ContextVar("llm_usage", default=None)


class ProviderTimeoutError(RuntimeError):
    """The language model provider timed out."""


def last_token_usage() -> dict | None:
    """Provider-reported token counts for the latest call in this context."""
    return _USAGE.get()


def call_llm(prompt: str, system: str = "", *, provider: str | None = None) -> str:
    _USAGE.set(None)
    provider = (provider if provider is not None else os.environ.get("LLM_PROVIDER", "mock")).strip().lower()
    if provider == "mock":
        response = _mock_llm(prompt, system)
    elif provider == "groq":
        response = _groq_llm(prompt, system)
    elif provider == "bedrock":
        response = _bedrock_llm(prompt, system)
    else:
        raise ValueError(
            "Unsupported LLM_PROVIDER. Choose one of: groq, mock, bedrock."
        )

    if _is_intent_classification(system):
        return _validate_intent(response)
    return response


def _is_intent_classification(system: str) -> bool:
    return "classify" in system.lower()


def _validate_intent(response: str) -> str:
    intent = response.strip().upper()
    if intent not in {"ACTION", "KNOWLEDGE"}:
        raise ValueError(
            "LLM returned an invalid intent; expected exactly ACTION or KNOWLEDGE."
        )
    return intent


def _mock_llm(prompt: str, system: str) -> str:
    """
    Deterministic rule-based stand-in for an LLM, used only in local/demo
    mode so the pipeline is fully runnable without AWS credentials.
    """
    p = prompt.lower()
    if "workflow supervisor" in system.lower():
        try:
            request = json.loads(prompt)["current_user_request"]
        except (json.JSONDecodeError, KeyError, TypeError):
            request = ""
        return json.dumps(
            {
                "tasks": [
                    {
                        "node": "knowledge",
                        "tool": "knowledge_retrieval",
                        "arguments": {"query": request},
                    }
                ],
                "clarification_question": None,
            }
        )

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

    if "Copy each complete evidence sentence verbatim" in prompt:
        return _mock_grounded_answer(prompt)

    # Knowledge-answer path: extract the context the RetrieverAgent passed
    # in and return the most relevant sentence(s) as a clean, readable
    # answer - instead of exposing the raw prompt/context wrapper text.
    # This is what a demo LLM call is standing in for; real providers
    # replace this block with a generated answer.
    if "context:" in p or "<retrieved_context>" in p:
        if "<retrieved_context>" in p:
            context_block = prompt.split("<retrieved_context>", 1)[-1].split(
                "</retrieved_context>", 1
            )[0]
        else:
            context_block = prompt.split("Context:", 1)[-1] if "Context:" in prompt else prompt.split("context:", 1)[-1]
        context_text = context_block.split("Question:")[0].strip()
        candidate_chunks = context_text.split("\n\n")

        # skip markdown title-only chunks (e.g. "[file.md] # Password Reset Policy")
        # and pick the first chunk that actually contains a real sentence.
        best = None
        for chunk in candidate_chunks:
            lines = chunk.splitlines()
            if lines and lines[0].startswith("["):
                lines = lines[1:]
            content = "\n".join(
                line for line in lines if not line.lstrip().startswith("#")
            ).strip()
            if content:
                best = content.split("\n\n", 1)[0].strip()
                break

        return best or ""

    return f"[mock response for prompt: {prompt[:60]}...]"


def _mock_grounded_answer(prompt: str) -> str:
    block, _, question = prompt.split("<retrieved_context>\n", 1)[-1].partition("\n</retrieved_context>\n")
    evidence = []
    token = None
    for line in block.splitlines():
        if line.startswith("[source="):
            token = next(iter(CITATION.findall(line)), None)
        elif token:
            evidence.extend((unit, token) for unit in evidence_units(line))
    stop = set("a an the do does is are am in at on of for to what when how which i my can should must use and also after before".split())

    def words(text):
        return set(re.findall(r"[a-z0-9]+", text.lower())) - stop

    selected = {}
    for clause in re.sub(r"^\s*Question:\s*", "", question).split("?"):
        query = words(clause)
        if not query or not evidence:
            continue
        unit, citation = max(
            evidence, key=lambda item: len(words(item[0]) & query) / max(1, len(words(item[0]))) ** 0.5
        )
        if len(words(unit) & query) >= min(2, len(query)):
            selected[unit] = citation
    return "\n".join(f"{unit} {token}" for unit, token in selected.items()) or "INSUFFICIENT_EVIDENCE"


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
    usage = result.get("usage", {})
    if isinstance(usage.get("input_tokens"), int) and isinstance(usage.get("output_tokens"), int):
        _USAGE.set({"prompt_tokens": usage["input_tokens"], "completion_tokens": usage["output_tokens"]})
    return result["content"][0]["text"]


def _groq_llm(prompt: str, system: str) -> str:
    """Call Groq's OpenAI-compatible chat completions API."""
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        raise ValueError(
            "GROQ_API_KEY is required when LLM_PROVIDER=groq. "
            "Set it in the environment or your untracked .env file."
        )
    try:
        timeout_seconds = float(os.environ.get("LLM_TIMEOUT_SECONDS", "30"))
    except ValueError as exc:
        raise ValueError("LLM_TIMEOUT_SECONDS must be a positive number.") from exc
    if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
        raise ValueError("LLM_TIMEOUT_SECONDS must be greater than zero.")

    if _is_intent_classification(system):
        system = (
            f"{system}\nReturn exactly one label: ACTION or KNOWLEDGE. "
            "Do not include punctuation or explanation."
        )

    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    try:
        client = Groq(
            api_key=api_key,
            timeout=timeout_seconds,
            max_retries=GROQ_MAX_RETRIES,
        )
        response = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=messages,
        )
    except APITimeoutError as exc:
        raise ProviderTimeoutError("Groq API request failed or timed out.") from exc
    except GroqError as exc:
        raise RuntimeError("Groq API request failed or timed out.") from exc

    usage = getattr(response, "usage", None)
    if usage is not None:
        _USAGE.set({
            key: value for key in ("prompt_tokens", "completion_tokens", "total_tokens")
            if isinstance(value := getattr(usage, key, None), int)
        })
    content = response.choices[0].message.content
    if not content or not content.strip():
        raise RuntimeError("Groq API returned an empty response.")
    return content.strip()
