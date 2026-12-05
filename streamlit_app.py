"""Entrypoint for the local Enterprise Agentic RAG workbench."""

from urllib.parse import urlsplit

import streamlit as st

from src.application.service import ApplicationService
from src.application.ui import apply_style, perform

st.set_page_config(page_title="Enterprise RAG Workbench", layout="wide")

loopback = {"127.0.0.1", "localhost", "::1"}
request_url = st.context.url
if st.get_option("server.address") not in loopback or (
    request_url and urlsplit(request_url).hostname not in loopback
):
    st.error("This single-user application is available only on loopback. Launch it from the repository root.")
    st.stop()

apply_style()
service = perform("Opening local workspaces…", ApplicationService, refresh=False)
if service is None:
    st.stop()

workspaces = service.workspaces()
by_id = {row["session_id"]: row for row in workspaces}
new_selection = st.session_state.pop("_new_workspace_selection", None)
if new_selection in by_id:
    st.session_state["workspace_picker"] = new_selection
if st.session_state.get("workspace_picker") not in by_id:
    st.session_state["workspace_picker"] = workspaces[0]["session_id"]

with st.sidebar:
    st.markdown('<p class="workbench-brand">Enterprise RAG Workbench</p>', unsafe_allow_html=True)
    st.caption("Local single-user demonstration")
    selected = st.selectbox(
        "Workspace", list(by_id), key="workspace_picker", format_func=lambda identifier: by_id[identifier]["name"]
    )
    if st.session_state.get("_last_workspace") != selected:
        perform("Selecting workspace…", lambda: service.select_workspace(selected), refresh=False)
        st.session_state["_last_workspace"] = selected
    with st.expander("New workspace"):
        with st.form("create-workspace", clear_on_submit=False):
            name = st.text_input("Workspace name", max_chars=60)
            if st.form_submit_button("Create workspace"):
                created = perform("Creating workspace…", lambda: service.create_workspace(name), refresh=False)
                if created:
                    st.session_state["_new_workspace_selection"] = created
                    st.rerun()
    st.divider()
    st.caption("Ticket and chat records are scoped to the selected workspace. Keep the server on this machine.")

st.session_state["_application_service"] = service
st.session_state["_selected_workspace"] = by_id[selected]
page = st.navigation([
    st.Page("src/application/pages/copilot.py", title="AI Copilot", default=True),
    st.Page("src/application/pages/operations.py", title="Operations Intelligence"),
    st.Page("src/application/pages/evaluation.py", title="AI Evaluation Analytics"),
], position="top")
page.run()
