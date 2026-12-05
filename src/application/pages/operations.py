"""Ticket analytics, detail and approved actions for one workspace."""

from datetime import datetime, timezone

import plotly.graph_objects as go
import streamlit as st

from src.application.service import PRIORITIES, STATUSES
from src.application.ui import PALETTE, chart, context, heading, perform, review_panel


def distributions(data):
    left, right = st.columns(2)
    with left:
        st.subheader("Ticket priorities")
        priorities = [label for label in PRIORITIES if label in data["priority"]]
        chart(go.Figure(go.Bar(
            x=priorities, y=[data["priority"][label] for label in priorities],
            marker_color=[PALETTE[PRIORITIES.index(label)] for label in priorities],
            hovertemplate="%{x}: %{y}<extra></extra>",
        )).update_yaxes(title="Tickets", dtick=1), "ticket-priorities")
    with right:
        st.subheader("Issue categories")
        categories = sorted(data["categories"].items(), key=lambda item: (item[1], item[0]))
        chart(go.Figure(go.Bar(
            x=[count for _, count in categories], y=[label for label, _ in categories], orientation="h",
            marker_color=PALETTE[1], hovertemplate="%{y}: %{x}<extra></extra>",
        )).update_xaxes(title="Tickets", dtick=1), "ticket-categories", height=max(260, 32 * len(categories) + 50))
    st.subheader("Tickets created")
    trend = data["created_by_day"]
    timeline = go.Figure(go.Scatter(
        x=list(trend), y=list(trend.values()), mode="lines+markers", fill="tozeroy",
        hovertemplate="%{x}: %{y} tickets<extra></extra>",
    )).update_yaxes(dtick=1, title="Tickets", rangemode="tozero")
    if len(trend) == 1:
        timeline.update_xaxes(type="category")
    else:
        timeline.update_xaxes(type="date", tickformat="%b %d")
    chart(timeline, "ticket-trend", height=220)
    st.caption("Creation dates use UTC.")


def ticket_detail(service, session, ticket_id, blocked):
    detail = perform("Reading the audit record…", lambda: service.ticket(session, ticket_id), refresh=False)
    if not detail or detail.get("error"):
        st.warning("Ticket not found in this workspace.")
        return
    with st.container(border=True):
        st.subheader(detail["ticket_id"])
        st.text(detail["description"])
        st.caption(f"{detail['status']} · {detail['priority']} priority · {detail['issue_type']}")
        st.caption(f"Created {detail['created_at'][:19].replace('T', ' ')} UTC")
        if detail["resolution_details"]:
            st.markdown("**Resolution**")
            st.text(detail["resolution_details"])
        with st.expander(f"Audit history · {len(detail['audit_history'])}"):
            for event in detail["audit_history"]:
                st.markdown("**" + event["event"].replace("_", " ").title() + "**")
                st.caption(event["occurred_at"][:19].replace("T", " ") + " UTC")
                after = event["details"].get("after") or {}
                before = event["details"].get("before") or {}
                for field in ("status", "priority", "issue_type", "description", "resolution_details"):
                    if after.get(field) != before.get(field):
                        st.text(f"{field.replace('_', ' ').title()}: {after.get(field, '')}")
                if event["details"].get("reason"):
                    st.text("Reason: " + event["details"]["reason"])

        with st.expander("Request a ticket update"):
            with st.form(f"update-{session}-{ticket_id}"):
                left, right = st.columns(2)
                status = left.selectbox("New status", STATUSES, index=STATUSES.index(detail["status"]))
                priority = right.selectbox("New priority", PRIORITIES, index=PRIORITIES.index(detail["priority"]))
                resolution = st.text_area("Resolution details", value=detail["resolution_details"], max_chars=1000)
                if st.form_submit_button("Request update", disabled=blocked):
                    changes = {
                        field: value for field, value in {
                            "status": status, "priority": priority, "resolution_details": resolution,
                        }.items() if detail[field] != value
                    }
                    if not changes:
                        st.info("Change the status, priority or resolution details first.")
                    else:
                        perform("Preparing ticket update for approval…", lambda: service.request_ticket_action(
                            session, "update_ticket", {"ticket_id": ticket_id, **changes}
                        ))
        with st.expander("Request escalation"):
            with st.form(f"escalate-{session}-{ticket_id}"):
                reason = st.text_area("Escalation reason", max_chars=1000)
                if st.form_submit_button("Request escalation", disabled=blocked or detail["status"] in {"Resolved", "Closed"}):
                    perform("Preparing escalation for approval…", lambda: service.request_ticket_action(
                        session, "escalate_ticket", {"ticket_id": ticket_id, "reason": reason}
                    ))


service, workspace = context()
session = workspace["session_id"]
heading("Operations Intelligence", "Monitor workspace tickets and review their changes.")
st.caption("Local demonstration. Counts and trends reflect this workspace’s saved tickets.")
data = perform("Reading the ticket register…", lambda: service.operations(session), refresh=False)
chat = perform("Checking for pending approvals…", lambda: service.chat(session, history_limit=1), refresh=False)
if data is None or chat is None:
    st.stop()
blocked = bool(chat["pending"] or chat["interrupted"])
records = data["records"]
review_panel(service, workspace, chat, key="operations")
if chat["turns"] and chat["turns"][-1]["trace"] and any(
    event["agent"] == "ActionAgent" for event in chat["turns"][-1]["trace"]
):
    with st.expander("Latest ticket workflow"):
        st.text(chat["turns"][-1]["answer"])

for column, label, value in zip(st.columns(4), ("Total", "Open", "Resolved", "Escalated"),
                                (len(records), *(data["status"].get(status, 0) for status in ("Open", "Resolved", "Escalated")))):
    column.metric(label, value)

with st.expander("Request a new ticket", expanded=not records and not blocked):
    with st.form(f"new-ticket-{session}"):
        description = st.text_area("Issue description", max_chars=1000)
        left, right = st.columns(2)
        issue_type = left.text_input("Issue category", value="support_request", max_chars=64, help="Use lowercase letters, numbers and underscores.")
        priority = right.selectbox("Priority", PRIORITIES, index=1)
        if st.form_submit_button("Request ticket", disabled=blocked):
            perform("Preparing ticket for approval…", lambda: service.request_ticket_action(
                session, "create_ticket", {"description": description, "issue_type": issue_type, "priority": priority}
            ))

st.subheader("Service health")
st.caption("Simulated service status returned by the MCP status tool.")
if st.button("Check service health"):
    result = perform("Checking simulated services through MCP…", lambda: service.service_health(session), refresh=False)
    if result is not None:
        st.session_state[f"health-{session}"] = (datetime.now(timezone.utc).strftime("%H:%M:%S UTC"), result)
health = st.session_state.get(f"health-{session}")
if health:
    timestamp, statuses = health
    for column, service_row in zip(st.columns(len(statuses)), statuses):
        if service_row["status"] == "Healthy":
            column.success(f"{service_row['system']} · {service_row['status']}")
        else:
            column.warning(f"{service_row['system']} · {service_row['status']}")
    st.caption(f"Checked at {timestamp}")

if not records:
    st.info("No tickets exist in this workspace yet.")
    st.stop()

distributions(data)
st.subheader("Ticket register")
search_col, status_col, priority_col, category_col = st.columns([2, 1, 1, 1])
search = search_col.text_input("Search tickets", key=f"search-{session}").strip().casefold()
statuses = status_col.multiselect("Filter by status", STATUSES, key=f"statuses-{session}")
priorities = priority_col.multiselect("Filter by priority", PRIORITIES, key=f"priorities-{session}")
categories = category_col.multiselect("Filter by category", sorted(data["categories"]), key=f"categories-{session}")
filtered = [
    row for row in records if (not statuses or row["status"] in statuses)
    and (not priorities or row["priority"] in priorities)
    and (not categories or row["issue_type"] in categories)
    and (not search or any(search in row[field].casefold() for field in ("ticket_id", "issue_type", "description")))
]
if not filtered:
    st.info("No tickets match the current filters.")
    st.stop()

st.dataframe([
    {"Ticket": row["ticket_id"], "Description": row["description"], "Status": row["status"],
     "Priority": row["priority"], "Category": row["issue_type"], "Created (UTC)": row["created_at"][:10]}
    for row in filtered
], hide_index=True, width="stretch")
identifiers = [row["ticket_id"] for row in filtered]
csv_data = perform("Preparing authorized export…", lambda: service.export_tickets(session, identifiers), refresh=False)
if csv_data is not None:
    st.download_button("Download filtered tickets", csv_data, file_name="workspace-tickets.csv", mime="text/csv",
                       on_click="ignore")
descriptions = {row["ticket_id"]: row["description"] for row in filtered}
ticket_id = st.selectbox(
    "Open a ticket", identifiers, index=None, placeholder="Select a ticket to see its details",
    format_func=lambda value: f"{value} · {descriptions[value][:52]}",
)
if ticket_id:
    ticket_detail(service, session, ticket_id, blocked)
