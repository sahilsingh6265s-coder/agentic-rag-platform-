"""Chat and approval interface."""

import streamlit as st

from src.application.service import PROVIDERS, RETRIEVAL_MODES, groq_available
from src.application.ui import context, heading, perform, review_panel

MODE_NAMES = {"tfidf": "TF-IDF", "semantic": "Semantic", "hybrid": "Hybrid"}
QUESTIONS = (
    "How often must I reset my password?",
    "What notice is required for critical executive meeting support?",
    "Summarize our conversation and ticket outcomes.",
)

service, workspace = context()
session = workspace["session_id"]
heading("Enterprise AI Copilot", "Ask the knowledge base, diagnose a service or request support.")
chat = perform("Reading conversation…", lambda: service.chat(session), refresh=False)
if chat is None:
    st.stop()
blocked = bool(chat["pending"] or chat["interrupted"])

with st.expander("Model and retrieval settings", expanded=False):
    with st.form(f"settings-{session}"):
        left, right = st.columns(2)
        provider = left.selectbox(
            "Provider", PROVIDERS, index=PROVIDERS.index(workspace["provider"]),
            format_func=lambda name: {"mock": "Mock", "groq": "Groq"}[name], disabled=blocked,
        )
        mode = right.selectbox(
            "Retrieval mode", RETRIEVAL_MODES, index=RETRIEVAL_MODES.index(workspace["retrieval_mode"]),
            format_func=MODE_NAMES.get, disabled=blocked,
        )
        if not groq_available():
            st.caption("Groq requires GROQ_API_KEY in the server environment. Mock works offline.")
        if blocked:
            st.caption("Finish the current request to change these settings.")
        if st.form_submit_button("Save configuration", disabled=blocked):
            perform("Saving configuration…", lambda: service.configure(session, provider, mode))

st.caption(f"Provider: {workspace['provider'].title()} · Retrieval: {MODE_NAMES[workspace['retrieval_mode']]}")

if not chat["turns"] and not blocked:
    with st.container(border=True):
        st.subheader("Start a conversation")
        st.caption("Policies and runbooks in this workspace are fictional demonstration material.")
        for index, question in enumerate(QUESTIONS):
            if st.button(question, key=f"example-{index}", width="stretch"):
                perform("Retrieving evidence and running the workflow…", lambda: service.send(session, question))

for turn in chat["turns"]:
    with st.chat_message("user"):
        st.text(turn["query"])
    with st.chat_message("assistant"):
        st.text(turn["answer"])
        if turn["trace"] and any(
            step["tool_outcome"] in {"planning_error", "error", "timed_out"} for step in turn["trace"]
        ):
            st.caption("The workflow did not finish every step. Review the execution trace for the recorded outcome.")
        if turn["citations"]:
            with st.expander(f"Supporting sources · {len(turn['citations'])}"):
                for citation in turn["citations"]:
                    st.text(citation["citation"])
                    details = [citation.get("section")]
                    if citation.get("page") is not None:
                        details.append(f"Page {citation['page']}")
                    st.caption(" · ".join(detail for detail in details if detail))
                    st.text(citation["excerpt"] or "The excerpt was not saved for this earlier response.")
        if turn["trace"]:
            with st.expander("Execution trace"):
                st.dataframe([
                    {
                        "Node": item["agent"], "Tools": ", ".join(item["selected_tools"] or []),
                        "Outcome": item["tool_outcome"], "Latency (ms)": item["latency_ms"],
                    }
                    for item in turn["trace"]
                ], hide_index=True, width="stretch")

if chat["pending"]:
    with st.chat_message("user"):
        st.text(chat["pending"]["query"])
review_panel(service, workspace, chat, key="copilot")
prompt = st.chat_input("Ask a question or request support", max_chars=2000, disabled=blocked)
if prompt:
    perform("Retrieving evidence and running the workflow…", lambda: service.send(session, prompt))
