import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src" / "agents"))

import llm_client
from groq import GroqError
import retriever_agent


def test_mock_provider_is_independent_of_local_mode(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("LOCAL_MODE", "false")

    assert llm_client.call_llm(
        "How often should I reset my password?",
        system="classify this query as ACTION or KNOWLEDGE",
    ) == "KNOWLEDGE"


def test_bedrock_provider_is_independent_of_local_mode(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "bedrock")
    monkeypatch.setenv("LOCAL_MODE", "true")
    monkeypatch.setattr(
        llm_client, "_bedrock_llm", lambda prompt, system: "Bedrock response"
    )

    assert llm_client.call_llm("Question") == "Bedrock response"


def test_mock_answer_extracts_tagged_retrieved_context():
    prompt = (
        "Use this context:\n<retrieved_context>\n"
        "[source=password_policy.md | citation=[password_policy.md#chunk-2] "
        "| section=Password Reset Policy]\n"
        "# Password Reset Policy\n\nReset every 90 days.\n"
        "</retrieved_context>\nQuestion: When?"
    )

    assert llm_client._mock_llm(prompt, "answer") == "Reset every 90 days."


def test_intent_response_is_normalized_and_validated(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setattr(llm_client, "_mock_llm", lambda prompt, system: " action \n")

    assert llm_client.call_llm("replace my laptop", system="classify intent") == "ACTION"

    monkeypatch.setattr(llm_client, "_mock_llm", lambda prompt, system: "Probably ACTION")
    with pytest.raises(ValueError, match="invalid intent"):
        llm_client.call_llm("replace my laptop", system="classify intent")


def test_groq_uses_expected_model_and_bounded_client_settings(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    calls = {}

    def fake_groq(**kwargs):
        calls["client"] = kwargs

        def create(**request):
            calls["request"] = request
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content="  Grounded answer.  ")
                    )
                ]
            )

        return SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        )

    monkeypatch.setattr(llm_client, "Groq", fake_groq)

    result = llm_client.call_llm("Question", system="Use the provided context.")

    assert result == "Grounded answer."
    assert calls["client"] == {
        "api_key": "test-key",
        "timeout": 30,
        "max_retries": llm_client.GROQ_MAX_RETRIES,
    }
    assert calls["request"]["model"] == "openai/gpt-oss-120b"
    assert calls["request"]["messages"] == [
        {"role": "system", "content": "Use the provided context."},
        {"role": "user", "content": "Question"},
    ]


def test_groq_intent_prompt_requires_a_single_valid_label(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    request = {}

    def fake_groq(**kwargs):
        def create(**completion_request):
            request.update(completion_request)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(message=SimpleNamespace(content="knowledge"))
                ]
            )

        return SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        )

    monkeypatch.setattr(llm_client, "Groq", fake_groq)

    assert llm_client.call_llm("Question", system="classify intent") == "KNOWLEDGE"
    assert "Return exactly one label: ACTION or KNOWLEDGE." in request["messages"][0]["content"]


def test_groq_requires_api_key_and_reports_sdk_failures(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(ValueError, match="GROQ_API_KEY is required"):
        llm_client.call_llm("Question")

    monkeypatch.setenv("GROQ_API_KEY", "test-key")

    def failing_groq(**kwargs):
        def create(**completion_request):
            raise GroqError("service unavailable")

        return SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        )

    monkeypatch.setattr(llm_client, "Groq", failing_groq)
    with pytest.raises(RuntimeError, match="Groq API request failed or timed out"):
        llm_client.call_llm("Question")


def test_invalid_provider_is_reported(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "unknown")

    with pytest.raises(ValueError, match="Unsupported LLM_PROVIDER"):
        llm_client.call_llm("Question")


def test_retriever_requests_context_only_answer(monkeypatch):
    class FakeRetriever:
        def __init__(self, data_dir):
            pass

        def retrieve(self, query, top_k):
            return [
                SimpleNamespace(
                    source="policy.md",
                    text="Reset every 90 days.",
                    chunk_id=1,
                    page=2,
                    section="Password policy",
                    score=0.9,
                )
            ]

    request = {}

    def fake_call_llm(prompt, system):
        request["prompt"] = prompt
        request["system"] = system
        return "Reset every 90 days."

    monkeypatch.setattr(retriever_agent, "Retriever", FakeRetriever)
    monkeypatch.setattr(retriever_agent, "call_llm", fake_call_llm)

    result = retriever_agent.RetrieverAgent(data_dir="unused").handle("When to reset?")

    assert result["answer"].startswith("Reset every 90 days.")
    assert "[policy.md#chunk-1]" in result["answer"]
    assert "source=policy.md" in request["prompt"]
    assert "page=2" in request["prompt"]
    assert "section=Password policy" in request["prompt"]
    assert result["citations"][0]["page"] == 2
    assert "only facts supported by the retrieved context" in request["system"]
    assert "never guess or use outside knowledge" in request["system"]


def test_retriever_rejects_insufficient_relevance_without_calling_llm(monkeypatch):
    class FakeRetriever:
        retrieval_mode = "tfidf"

        def __init__(self, data_dir):
            pass

        def retrieve(self, query, top_k):
            return [
                SimpleNamespace(
                    source="policy.md",
                    text="Unrelated policy section.",
                    chunk_id=1,
                    score=0.01,
                )
            ]

    monkeypatch.setattr(retriever_agent, "Retriever", FakeRetriever)
    monkeypatch.setattr(
        retriever_agent,
        "call_llm",
        lambda *args, **kwargs: pytest.fail("LLM must not run without evidence"),
    )

    result = retriever_agent.RetrieverAgent(data_dir="unused").handle("Unknown topic")

    assert result["sources"] == []
    assert result["citations"] == []
    assert "sufficiently relevant information" in result["answer"]


def test_retriever_rejects_fabricated_citations(monkeypatch):
    class FakeRetriever:
        retrieval_mode = "tfidf"

        def __init__(self, data_dir):
            pass

        def retrieve(self, query, top_k):
            return [
                SimpleNamespace(
                    source="policy.md",
                    text="Supported policy fact.",
                    chunk_id=4,
                    page=2,
                    section="Access",
                    score=0.9,
                )
            ]

    monkeypatch.setattr(retriever_agent, "Retriever", FakeRetriever)
    monkeypatch.setattr(
        retriever_agent,
        "call_llm",
        lambda *args, **kwargs: "Fact [invented.md#chunk-99]",
    )

    with pytest.raises(RuntimeError, match="citation that was not present"):
        retriever_agent.RetrieverAgent(data_dir="unused").handle("Policy question")


@pytest.mark.parametrize("timeout", ["not-a-number", "0"])
def test_groq_rejects_invalid_timeout(monkeypatch, timeout):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", timeout)

    with pytest.raises(ValueError, match="LLM_TIMEOUT_SECONDS"):
        llm_client.call_llm("Question")
