"""Shared Streamlit layout and presentation helpers."""

import sqlite3

import plotly.graph_objects as go
import streamlit as st

from src.application.service import WorkspaceError

PALETTE = ("#0F766E", "#3E6A91", "#D38D41", "#6476A3", "#6E879A", "#A080A4")

_STYLE = """
<style>
  [data-testid="stMainBlockContainer"] { max-width: 1250px; padding-top: 2.2rem; }
  [data-testid="stSidebarContent"] { border-right: 1px solid #DDE6EE; }
  [data-testid="stHeading"] h1 { letter-spacing: -.045em; line-height: 1.15; }
  [data-testid="stHeading"] h2 { letter-spacing: -.025em; }
  [data-testid="stMetric"] { background: #FFFFFF; padding: 15px 17px; border-radius: 10px; }
  [data-testid="stMetricValue"] { font-variant-numeric: tabular-nums; }
  [data-testid="stChatMessage"] { border: 1px solid #E1EAF0; border-radius: 12px; }
  [data-testid="stText"] { white-space: pre-wrap; overflow-wrap: anywhere; }
  .workbench-header { padding: 3px 0 20px; border-bottom: 1px solid #DAE5ED; margin-bottom: 16px; }
  .workbench-header h1 { font-size: clamp(2rem, 4vw, 3rem); letter-spacing: -.055em;
    margin: 0 0 7px; padding: 0; color: #132638; }
  .workbench-header p { margin: 0; color: #52687C; font-size: 1.02rem; }
  .workbench-brand { font-weight: 750; font-size: 1.15rem; color: #123349; margin-bottom: 0; }
  @media (max-width: 640px) {
    [data-testid="stMainBlockContainer"] { padding: 1.25rem 1rem 6rem; }
    .workbench-header { margin-bottom: 12px; padding-bottom: 12px; }
  }
</style>
"""


def apply_style():
    st.markdown(_STYLE, unsafe_allow_html=True)


def heading(title, description):
    # Titles and descriptions are authored here, never passed in from user/model data.
    st.markdown(
        f'<div class="workbench-header"><h1>{title}</h1><p>{description}</p></div>',
        unsafe_allow_html=True,
    )


def context():
    return st.session_state["_application_service"], st.session_state["_selected_workspace"]


def perform(message, action, *, refresh=True):
    with st.spinner(message, show_time=True):
        try:
            result = action()
        except (WorkspaceError, ValueError) as exc:
            st.error(str(exc))
            return None
        except sqlite3.OperationalError:
            st.error("The local records are busy or unavailable. Refresh and try again.")
            return None
        except (OSError, RuntimeError):
            st.error("The operation could not finish. Refresh to check its saved status before retrying.")
            return None
    if refresh:
        st.rerun()
    return result


def review_panel(service, workspace, chat, *, key):
    session = workspace["session_id"]
    pending = chat["pending"]
    if pending:
        with st.container(border=True):
            st.subheader("Approval required")
            st.text(pending["message"])
            left, right, _ = st.columns([1, 1, 3])
            if left.button("Approve", type="primary", key=f"{key}-approve-{pending['action_id']}"):
                perform("Applying approved action…", lambda: service.decide(session, pending["action_id"], True))
            if right.button("Reject", key=f"{key}-reject-{pending['action_id']}"):
                perform("Recording rejection…", lambda: service.decide(session, pending["action_id"], False))
    elif chat["interrupted"]:
        st.warning("A previous request was interrupted. Recover the saved workflow before starting another request.")
        if st.button("Recover request", key=f"{key}-recover"):
            perform("Recovering the saved workflow…", lambda: service.recover(session))


def chart(figure: go.Figure, key: str, *, height=280):
    figure.update_layout(
        height=height, margin=dict(l=10, r=12, t=12, b=12),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="system-ui, sans-serif", color="#314D61"),
        colorway=list(PALETTE), legend=dict(orientation="h", y=1.12),
    )
    figure.update_xaxes(gridcolor="#E4ECF2", zeroline=False)
    figure.update_yaxes(gridcolor="#E4ECF2", zeroline=False)
    st.plotly_chart(figure, key=key, width="stretch", config={"displayModeBar": False})
