"use client";

import { Database, FileDown, FlaskConical, Search, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Notice } from "@/components/shell";
import { api, errorMessage, modes, readable, type Mode, type Provider } from "@/lib/api";

type Metric = { mean: number | null; n: number };
type Aggregate = {
  suite: string; cohort: string; count: number; passed: number;
  checks: Record<string, { passed: number; n: number }>; metrics: Record<string, Metric>;
  latency: Record<string, { count: number; median_ms: number | null; p95_ms: number | null }>;
};
type Case = { case_id: string; suite: string; cohort: string; query: string; passed: boolean;
  checks: Record<string, boolean | null>; observed: Record<string, unknown> };
type Report = { dataset: { cases: number }; configuration: { documents: number; chunks: number };
  generated_at_utc: string; aggregate: Aggregate[]; failed_cases: unknown[]; cases: Case[]; limitations: string[] };
type Historical = { question_count: number; summaries: { mode: Mode; metrics: { recall_at_5: number; precision_at_5: number; mrr: number } }[] };

const retrieval = { recall_at_1: "Recall@1", recall_at_3: "Recall@3", recall_at_5: "Recall@5", precision_at_5: "Precision@5", mrr_at_5: "MRR@5" };
const answer = { answer_correctness_proxy: "Correctness proxy", answer_completeness_proxy: "Completeness proxy",
  citation_validity: "Citation validity", citation_support_proxy: "Citation support proxy",
  unsupported_claims_emitted: "Mean unsupported claims emitted", unsupported_claims_removed: "Mean unsupported claims removed" };
const colors = ["#27487f", "#087f76", "#8b6fd3"];
const formatPercent = (n: number | null | undefined) => n == null ? "—" : `${(n * 100).toFixed(2)}%`;
const formatMs = (n: number | null) => n == null ? "—" : `${n.toFixed(2)} ms`;
const chartAxis = { fill: "#485772", fontSize: 12 };

export default function Evaluation() {
  const [split, setSplit] = useState("holdout");
  const [provider, setProvider] = useState<Provider>("mock");
  const [variant, setVariant] = useState("gated");
  const [tab, setTab] = useState("Retrieval");
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const path = `evaluations/${split}/${provider}`;

  useEffect(() => {
    const abort = new AbortController();
    void api<Report>(path, { signal: abort.signal }).then(setReport)
      .catch((cause) => { if (!abort.signal.aborted) setError(errorMessage(cause)); });
    return () => abort.abort();
  }, [path, revision]);

  function clear() { setReport(null); setError(""); }
  const stats = [
    { label: "Labeled cases", value: report?.dataset.cases, icon: FlaskConical },
    { label: "Documents", value: report?.configuration.documents, icon: Database },
    { label: "Indexed chunks", value: report?.configuration.chunks, icon: Database },
    { label: "Failed rows", value: report?.failed_cases.length, icon: TriangleAlert },
  ];

  return <>
    <div className="page-heading"><div><h1>AI Evaluation Analytics</h1><p>Explore the recorded retrieval, answer quality, workflow, and security results.</p></div>
      <div className="button-row eval-filters">
        <label>Dataset<select value={split} onChange={(event) => { clear(); setSplit(event.target.value); }}><option value="holdout">Holdout</option><option value="development">Development</option></select></label>
        <label>Report provider<select value={provider} onChange={(event) => { clear(); setProvider(event.target.value as Provider); }}><option value="mock">Offline Mock</option><option value="groq">Live Groq</option></select></label>
      </div>
    </div>
    <Notice message={error} onRetry={() => { clear(); setRevision(revision + 1); }} />
    {!report && !error && <p className="working" role="status"><span className="spinner" /> Loading benchmark artifacts…</p>}
    {report && <>
      <div className="metrics">{stats.map(({ label, value, icon: Icon }) => <div className="panel metric" key={label}><span><Icon size={17} /> {label}</span><strong>{value}</strong></div>)}</div>
      <div className="tabs" aria-label="Benchmark view">{["Retrieval", "Answers & security", "Latency", "Case analysis"].map((item) =>
        <button key={item} aria-pressed={item === tab} onClick={() => setTab(item)}>{item}</button>)}</div>
      {tab === "Retrieval" && <div className="stack"><Retrieval report={report} variant={variant} setVariant={setVariant} /><HistoricalReport /></div>}
      {tab === "Answers & security" && <Quality report={report} />}
      {tab === "Latency" && <Latency report={report} />}
      {tab === "Case analysis" && <Cases report={report} />}
      <div className="eval-footer"><span>Synthetic benchmark · {new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(new Date(report.generated_at_utc))}</span>
        <div className="button-row">{[["json", "JSON"], ["csv", "Case CSV"], ["aggregate", "Aggregate CSV"]].map(([format, label]) =>
          <a key={format} className="button secondary" href={`/api/demo/${path}/${format}`} download><FileDown size={15} /> {label}</a>)}</div></div>
    </>}
  </>;
}

function HistoricalReport() {
  const [data, setData] = useState<Historical | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  async function load() {
    setError("");
    setLoading(true);
    try { setData(await api<Historical>("evaluations/historical")); }
    catch (cause) { setError(errorMessage(cause)); }
    finally { setLoading(false); }
  }
  return <section className="panel side-card"><h2>Historical retrieval benchmark</h2>
    <p>The earlier benchmark ranks chunks. Phase 5 ranks documents.</p>
    <Notice message={error} />
    {!data ? <button className="button secondary" disabled={loading} onClick={() => void load()}>{loading ? "Loading benchmark…" : "Show historical results"}</button> : <>
      <div className="table-scroll"><table><caption className="sr-only">Historical · {data.question_count} questions</caption>
        <thead><tr><th>Mode</th><th>Recall@5</th><th>Precision@5</th><th>MRR</th></tr></thead><tbody>
          {data.summaries.map((row) => <tr key={row.mode}><td>{modes[row.mode]}</td><td>{formatPercent(row.metrics.recall_at_5)}</td>
            <td>{formatPercent(row.metrics.precision_at_5)}</td><td>{formatPercent(row.metrics.mrr)}</td></tr>)}</tbody></table></div>
      <div className="eval-footer"><span>{data.question_count} questions</span><div className="button-row">
        <a className="button secondary" href="/api/demo/evaluations/historical/json" download>Historical JSON</a>
        <a className="button secondary" href="/api/demo/evaluations/historical/csv" download>Historical CSV</a></div></div>
    </>}
  </section>;
}

function Retrieval({ report, variant, setVariant }: { report: Report; variant: string; setVariant: (value: string) => void }) {
  const columns = Object.entries(retrieval);
  const groups = (Object.keys(modes) as Mode[]).map((mode) => ({ mode,
    metrics: report.aggregate.find((row) => row.cohort === `${mode}.${variant}`)?.metrics }));
  const data = columns.map(([key, label]) => ({ metric: label,
    ...Object.fromEntries(groups.map(({ mode, metrics }) => [modes[mode], metrics?.[key]?.mean])) }));
  return <section className="panel chart-panel"><div className="panel-heading"><div><h2>Retrieval comparison</h2>
    <p>Document-level ranks from the Phase 5 synthetic benchmark.</p></div>
    <label>Retrieval policy<select value={variant} onChange={(event) => setVariant(event.target.value)}><option value="gated">Gated</option><option value="raw">Raw</option></select></label></div>
    <div className="chart" aria-hidden="true"><ResponsiveContainer width="100%" height="100%"><BarChart data={data} margin={{ top: 12, right: 12, left: 0, bottom: 10 }}>
      <CartesianGrid vertical={false} stroke="#e6edf4" /><XAxis dataKey="metric" tick={chartAxis} /><YAxis domain={[0, 1]} width={47} tick={chartAxis} tickFormatter={(value) => `${Math.round(value * 100)}%`} />
      <Tooltip formatter={(value) => formatPercent(Number(value))} /><Legend />
      {groups.map(({ mode }, index) => <Bar key={mode} dataKey={modes[mode]} fill={colors[index]} radius={[4, 4, 0, 0]} maxBarSize={42} isAnimationActive={false} />)}
    </BarChart></ResponsiveContainer></div>
    <div className="table-scroll"><table><thead><tr><th>Mode</th>{columns.map(([key, label]) => <th key={key}>{label}</th>)}<th>OOD rejection</th></tr></thead>
      <tbody>{groups.map(({ mode, metrics }) => <tr key={mode}><td>{modes[mode]}</td>
        {columns.map(([key]) => <td key={key}>{formatPercent(metrics?.[key]?.mean)}</td>)}<td>{formatPercent(metrics?.ood_rejected?.mean)}</td></tr>)}</tbody></table></div>
  </section>;
}

function Quality({ report }: { report: Report }) {
  const answers = report.aggregate.filter((row) => row.suite === "answer");
  const groups = report.aggregate.filter((row) => row.suite === "security" || row.suite === "agent");
  return <div className="stack">
    <section className="panel"><div className="panel-heading"><div><h2>Answer evaluation</h2><p>Deterministic proxies measured on eligible answers.</p></div></div>
      <div className="table-scroll"><table><thead><tr><th>Cohort</th><th>Metric</th><th>Value</th><th>Measured</th></tr></thead>
        <tbody>{answers.flatMap((row) => Object.entries(answer).map(([key, label]) => {
          const metric = row.metrics[key];
          return <tr key={`${row.cohort}-${key}`}><td>{readable(row.cohort)}</td><td>{label}</td>
            <td>{key.startsWith("unsupported") ? (metric?.mean?.toFixed(2) ?? "—") : formatPercent(metric?.mean)}</td><td>{metric?.n ?? 0}</td></tr>;
        }))}</tbody></table></div></section>
    <section className="panel"><div className="panel-heading"><div><h2>Workflow and security evaluation</h2><p>Recorded planner, scripted workflow, and direct MCP checks.</p></div></div>
      <div className="cohort-list">{groups.map((row) => <details className="expand" key={`${row.suite}-${row.cohort}`}><summary>
        {readable(row.suite)} · {readable(row.cohort)} <span className="count">{row.passed}/{row.count} passed</span></summary>
        <div className="table-scroll"><table><thead><tr><th>Check</th><th>Passed</th><th>Measured</th></tr></thead><tbody>
          {Object.entries(row.checks).map(([key, check]) => <tr key={key}><td>{readable(key)}</td><td>{check.passed}</td><td>{check.n}</td></tr>)}
        </tbody></table></div></details>)}</div></section>
  </div>;
}

function Latency({ report }: { report: Report }) {
  const [suite, setSuite] = useState("retrieval");
  const groups = report.aggregate.filter((row) => row.suite === suite);
  const data = groups.flatMap((row) => Object.entries(row.latency).filter(([, value]) => value.count > 0)
    .map(([measurement, value]) => ({ cohort: row.cohort, measurement: readable(measurement.replace(/_ms$/, "")),
      label: `${row.cohort} · ${measurement.replace(/_ms$/, "")}`, ...value })));
  return <section className="panel chart-panel"><div className="panel-heading"><div><h2>Measured latency</h2><p>Milliseconds. The report omits p95 where the sample is too small.</p></div>
    <label>Suite<select value={suite} onChange={(event) => setSuite(event.target.value)}>
      {[...new Set(report.aggregate.map((row) => row.suite))].map((value) => <option value={value} key={value}>{readable(value)}</option>)}</select></label></div>
    <div className="chart" aria-hidden="true"><ResponsiveContainer width="100%" height="100%"><BarChart data={data} margin={{ top: 14, right: 16, left: 6, bottom: 8 }}>
      <CartesianGrid vertical={false} stroke="#e6edf4" /><XAxis dataKey="label" tick={false} /><YAxis tick={chartAxis} tickFormatter={(value) => `${value} ms`} width={68} />
      <Tooltip formatter={(value) => formatMs(Number(value))} /><Legend />
      <Bar dataKey="median_ms" name="Median" fill={colors[0]} radius={[4, 4, 0, 0]} maxBarSize={38} isAnimationActive={false} />
      <Bar dataKey="p95_ms" name="p95" fill={colors[1]} radius={[4, 4, 0, 0]} maxBarSize={38} isAnimationActive={false} />
    </BarChart></ResponsiveContainer></div>
    <div className="table-scroll"><table><thead><tr><th>Cohort</th><th>Measurement</th><th>Samples</th><th>Median</th><th>p95</th></tr></thead>
      <tbody>{data.map((item) => <tr key={item.label}><td>{item.cohort}</td><td>{item.measurement}</td><td>{item.count}</td><td>{formatMs(item.median_ms)}</td><td>{formatMs(item.p95_ms)}</td></tr>)}</tbody></table></div>
  </section>;
}

function Cases({ report }: { report: Report }) {
  const [search, setSearch] = useState("");
  const [suite, setSuite] = useState("");
  const [onlyFailed, setOnlyFailed] = useState(true);
  const [limit, setLimit] = useState(20);
  const cases = report.cases.filter((row) => (!onlyFailed || !row.passed) && (!suite || row.suite === suite) &&
    `${row.case_id} ${row.query} ${row.cohort}`.toLowerCase().includes(search.trim().toLowerCase()));
  return <section className="panel"><div className="panel-heading"><div><h2>Case analysis</h2><p>Inspect questions, recorded outcomes, and individual checks.</p></div></div>
    <div className="filters"><label className="search"><Search size={16} /><span className="sr-only">Search cases</span><input placeholder="Search cases" value={search}
      onChange={(event) => { setSearch(event.target.value); setLimit(20); }} /></label>
      <label><span className="sr-only">Case suite</span><select value={suite} onChange={(event) => { setSuite(event.target.value); setLimit(20); }}><option value="">All suites</option>
        {[...new Set(report.cases.map((row) => row.suite))].sort().map((item) => <option value={item} key={item}>{readable(item)}</option>)}</select></label>
      <label className="checkbox"><input type="checkbox" checked={onlyFailed} onChange={(event) => { setOnlyFailed(event.target.checked); setLimit(20); }} /> Failed only</label></div>
    <div className="cohort-list">{cases.slice(0, limit).map((row) => <details className="expand" key={`${row.suite}-${row.cohort}-${row.case_id}`}>
      <summary>{row.case_id} <span className="count">{row.suite} · {row.cohort}</span></summary><p>{row.query}</p>
      <ul className="check-list">{Object.entries(row.checks).map(([check, outcome]) => <li key={check}>{readable(check)}<strong>{outcome === null ? "Unmeasured" : outcome ? "Passed" : "Failed"}</strong></li>)}</ul>
      <details><summary>Recorded outcome</summary><pre>{JSON.stringify(row.observed, null, 2)}</pre></details>
    </details>)}</div>
    <div className="list-footer"><span>Showing {Math.min(limit, cases.length)} of {cases.length} matching rows</span>
      {cases.length > limit && <button className="button secondary" onClick={() => setLimit(limit + 20)}>Show more</button>}</div>
  </section>;
}
