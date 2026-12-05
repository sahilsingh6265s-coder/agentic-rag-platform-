"""Render a session recap from persisted requests and outcomes."""

import re

_SUMMARY_REQUEST = re.compile(
    r"^(?:please\s+|(?:can|could|would) you\s+)?"
    r"(?:summari[sz]e|recap|give me (?:a|the) summary of)\s+"
    r"(?:this conversation|our conversation|my (?:conversation|requests|reported issues|ticket history)"
    r"|(?:the )?issues i (?:reported|raised)|what (?:i|we) (?:reported|discussed|requested))\b",
    re.IGNORECASE,
)
_FOLLOW_UP_ACTION = re.compile(
    r"(?:\band\s+(?:then\s+)?|[.!?]\s+|\bthen\s+)"
    r"(?:please\s+)?(?:create|open|close|file|update|escalate|resolve|cancel)\s+",
    re.IGNORECASE,
)


def is_conversation_summary(query: str) -> bool:
    return bool(_SUMMARY_REQUEST.match(query)) and not _FOLLOW_UP_ACTION.search(query)


def render_conversation_summary(history, tickets: list[dict]) -> str:
    requests = {}
    declined = []
    seen_runs = set()
    for snapshot in history:
        state = snapshot.values
        run_id = state.get("run_id")
        if snapshot.next or not run_id or run_id in seen_runs:
            continue
        last_event = next(
            (event for event in reversed(state.get("trace", [])) if event["run_id"] == run_id),
            {},
        )
        if last_event.get("agent") not in {"VerificationAgent", "ClarificationAgent"}:
            continue
        seen_runs.add(run_id)
        query = state["query"]
        if not is_conversation_summary(query):
            requests.setdefault(query, None)
        for task, result in zip(state.get("tasks", []), state.get("task_results", [])):
            if result.get("cancelled") is True and task["tool"] == result["tool"]:
                operation = {
                    "create_ticket": "Create ticket",
                    "update_ticket": "Update ticket",
                    "escalate_ticket": "Escalate ticket",
                }[task["tool"]]
                # Creation descriptions distinguish multiple proposals made in the same turn.
                detail = task["arguments"]["description"] if task["tool"] == "create_ticket" else query
                declined.append(f"- {operation}: {_excerpt(detail)}")

    request_lines = [f"- {_excerpt(query)}" for query in reversed(requests)]
    created_lines = [
        f"- {ticket['ticket_id']} — {_excerpt(ticket['original_description'])} "
        f"(current status: {ticket['status']})"
        for ticket in tickets
    ]
    return "\n\n".join((
        "Reported issues and requests\n" + ("\n".join(request_lines) or "No prior requests recorded."),
        "Created tickets\n" + ("\n".join(created_lines) or "No tickets recorded for this session."),
        "Cancelled requests (approval declined)\n" + (
            "\n".join(declined) or "No declined approvals found in the available checkpoints."
        ),
    ))


def _excerpt(text: str) -> str:
    single_line = " ".join(text.split())
    return single_line if len(single_line) <= 300 else single_line[:297] + "..."
