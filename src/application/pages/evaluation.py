"""Explore JSON aggregates and CSV case-level evidence from Phase 5."""

import plotly.graph_objects as go
import streamlit as st

from src.application.reports import ReportRepository, ReportUnavailable
from src.application.ui import chart, heading

MODES = {"tfidf": "TF-IDF", "semantic": "Semantic", "hybrid": "Hybrid"}
RETRIEVAL = {
    "recall_at_1": "Recall@1", "recall_at_3": "Recall@3", "recall_at_5": "Recall@5",
    "precision_at_5": "Precision@5", "mrr_at_5": "MRR@5",
}
ANSWER = {
    "answer_correctness_proxy": "Correctness proxy", "answer_completeness_proxy": "Completeness proxy",
    "citation_validity": "Citation validity", "citation_support_proxy": "Deterministic citation support",
    "unsupported_claims_emitted": "Mean unsupported claims emitted",
    "unsupported_claims_removed": "Mean unsupported claims removed",
}


def percentage(value):
    return "Not measured" if value is None else f"{value:.2%}"


def metric(group, key):
    return group.get("metrics", {}).get(key, {}).get("mean")


def retrieval_panel(report, repository):
    variant = st.radio("Retrieval policy", ("gated", "raw"), horizontal=True, format_func=str.title)
    groups = {item["cohort"].split(".")[0]: item for item in report.groups("retrieval")
              if item["cohort"].endswith(f".{variant}")}
    rows = []
    graph = go.Figure()
    for key, mode in MODES.items():
        group = groups.get(key, {})
        rows.append({
            "Mode": mode, **{label: percentage(metric(group, field)) for field, label in RETRIEVAL.items()},
            "OOD rejection": percentage(metric(group, "ood_rejected")),
        })
        graph.add_bar(name=mode, x=list(RETRIEVAL.values()), y=[metric(group, field) for field in RETRIEVAL],
                      hovertemplate="%{x}: %{y:.2%}<extra>%{fullData.name}</extra>")
    graph.update_layout(barmode="group")
    graph.update_yaxes(range=[0, 1.03], tickformat=".0%")
    chart(graph, "phase5-retrieval", height=340)
    st.dataframe(rows, hide_index=True, width="stretch")
    st.caption("Phase 5 ranks distinct documents from a 50-chunk candidate pool. Out-of-domain rejection uses OOD cases only.")
    try:
        count, summaries = repository.historical()
    except ReportUnavailable as exc:
        st.info(str(exc))
        return
    with st.expander("Compare with the historical retrieval benchmark"):
        st.caption(f"Historical report: {count} questions and 20 documents, ranked by chunks. Phase 5 uses distinct document ranks on the expanded corpus.")
        old = {item["mode"]: item["metrics"]["recall_at_5"] for item in summaries}
        graph = go.Figure()
        graph.add_bar(name=f"Historical · {count} questions", x=list(MODES.values()), y=[old.get(k) for k in MODES])
        graph.add_bar(name=f"Phase 5 · {report.data['split']} · {variant}", x=list(MODES.values()),
                      y=[metric(groups.get(k, {}), "recall_at_5") for k in MODES])
        graph.update_layout(barmode="group")
        graph.update_yaxes(title="Recall@5", range=[0, 1.03], tickformat=".0%")
        chart(graph, "historical-comparison")


def checks_table(groups):
    st.dataframe([
        {"Cohort": group["cohort"], "Check": name.replace("_", " ").capitalize(),
         "Passed": count["passed"], "Measured": count["n"],
         "Pass rate": percentage(count["passed"] / count["n"] if count["n"] else None)}
        for group in groups for name, count in group["checks"].items()
    ], hide_index=True, width="stretch")


def quality_panel(report):
    answer_groups = report.groups("answer")
    st.subheader("Answer and citation quality")
    st.caption("Automated deterministic proxies. Denominators reflect the eligible answers for each check.")
    st.dataframe([
        {"Cohort": group["cohort"], "Metric": label,
         "Value": (f"{metric(group, field):.2f}" if field.startswith("unsupported") and metric(group, field) is not None
                   else percentage(metric(group, field))),
         "Measured": group.get("metrics", {}).get(field, {}).get("n", 0)}
        for group in answer_groups for field, label in ANSWER.items()
    ], hide_index=True, width="stretch")
    st.subheader("Agent execution and security")
    st.caption("Scripted plans measure orchestration with controlled inputs. Native planning uses the selected provider. Protocol probes call MCP directly.")
    summaries = report.groups("agent") + report.groups("security")
    figure = go.Figure()
    for suite in ("agent", "security"):
        rows = [group for group in summaries if group["suite"] == suite]
        figure.add_bar(name=suite.title(), x=[group["cohort"] for group in rows],
                       y=[group["passed"] / group["count"] for group in rows],
                       text=[f"{group['passed']}/{group['count']}" for group in rows],
                       textposition="outside")
    figure.update_layout(barmode="group")
    figure.update_yaxes(title="All checks passed", range=[0, 1.15], tickformat=".0%")
    chart(figure, "agent-security")
    with st.expander("Agent checks"):
        checks_table(report.groups("agent"))
    with st.expander("Security checks"):
        checks_table(report.groups("security"))


def latency_panel(report):
    st.subheader("Measured latency")
    st.caption("Milliseconds. A blank percentile in the report means there were too few samples.")
    records = []
    for row in report.data["aggregate"]:
        for timed, values in row["latency"].items():
            median, p95 = values["median_ms"], values["p95_ms"]
            records.append({
                "Suite": row["suite"], "Cohort": row["cohort"], "Measurement": timed.removesuffix("_ms"),
                "Samples": values["count"], "Median (ms)": f"{median:.2f}" if median is not None else "Not measured",
                "p95 (ms)": f"{p95:.2f}" if p95 is not None else "Not measured",
            })
    st.dataframe(records, hide_index=True, width="stretch")


def failure_panel(report):
    search = st.text_input("Search case ID or question").casefold().strip()
    suite = st.selectbox("Case suite", ("All", *sorted({case["suite"] for case in report.cases})))
    failed = st.checkbox("Show failed cases only", value=True)
    cases = [
        item for item in report.cases if (not failed or not item["passed"])
        and (suite == "All" or item["suite"] == suite)
        and (not search or search in f"{item['case_id']} {item['query']} {item['cohort']}".casefold())
    ]
    st.caption(f"{len(cases)} of {len(report.cases)} evaluation rows")
    if not cases:
        st.info("No cases match the current filters.")
        return
    st.dataframe([
        {"Case": item["case_id"], "Suite": item["suite"], "Cohort": item["cohort"],
         "Question": item["query"], "Passed": item["passed"],
         "Failed checks": ", ".join(name for name, outcome in item["checks"].items() if outcome is False)}
        for item in cases
    ], hide_index=True, width="stretch")
    chosen = st.selectbox(
        "Inspect case", range(len(cases)), index=None,
        format_func=lambda index: f"{cases[index]['case_id']} · {cases[index]['cohort']}",
    )
    if chosen is not None:
        row = cases[chosen]
        st.text(row["query"])
        st.json({field: row[field] for field in ("checks", "metrics", "observed", "error")})


heading("AI Evaluation Analytics", "Inspect retrieval, grounding, workflow and security evidence.")
first, second, _ = st.columns([1, 1, 2])
split = first.selectbox("Dataset", ("holdout", "development"), format_func=str.title)
provider = second.selectbox("Report provider", ("mock", "groq"), format_func=lambda key: "Mock" if key == "mock" else "Live Groq")
repository = ReportRepository()
try:
    report = repository.load(split, provider)
except ReportUnavailable as exc:
    st.warning(str(exc))
    st.caption("Generate the missing report with the Phase 5 evaluation command in the README.")
    st.stop()

stats = report.data["configuration"]
for column, label, value in zip(st.columns(4), ("Labeled cases", "Documents", "Chunks", "Failed rows"),
                                (report.data["dataset"]["cases"], stats["documents"], stats["chunks"],
                                 len(report.data["failed_cases"]))):
    column.metric(label, value)
st.caption(f"Phase 5 · {split.title()} · {'Live Groq' if provider == 'groq' else 'Offline mock'} · Fictional test corpus")
retrieval_tab, quality_tab, latency_tab, cases_tab, source_tab = st.tabs(
    ("Retrieval", "Answers & agents", "Latency", "Case analysis", "Report details")
)
with retrieval_tab:
    retrieval_panel(report, repository)
with quality_tab:
    quality_panel(report)
with latency_tab:
    latency_panel(report)
with cases_tab:
    failure_panel(report)
with source_tab:
    st.subheader("Model configuration")
    st.text(stats["llm"])
    st.json({key: value for key, value in stats.items() if key != "corpus_file_sha256"}, expanded=False)
    st.subheader("Evaluation methodology")
    for label, detail in report.data["methodology"].items():
        st.markdown("**" + label.replace("_", " ").title() + "**")
        st.text(detail if detail is not None else "Not measured")
    st.subheader("Limitations")
    for item in report.data["limitations"]:
        st.text(item)
    for name, data in report.downloads.items():
        kind = "application/json" if name.endswith(".json") else "text/csv"
        st.download_button(f"Download {name}", data, file_name=name, mime=kind, on_click="ignore")
