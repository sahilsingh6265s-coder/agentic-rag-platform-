"use client";

import { Activity, CircleCheck, Clock3, ListFilter, Plus, Search, TicketCheck } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Notice, useDemo } from "@/components/shell";
import { Approval } from "@/components/workflow";
import { api, errorMessage, priorities, readable, statuses, type Conversation, type Pending,
  type Ticket, type TicketDetail, type Tickets } from "@/lib/api";

type Operation = "create" | "update" | "escalate";
type Service = { system: string; status: string };

const date = (value: string) => new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));

export default function Operations() {
  const demo = useDemo();
  const [list, setList] = useState<Tickets | null>(null);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [priority, setPriority] = useState("");
  const [offset, setOffset] = useState(0);
  const [detail, setDetail] = useState<TicketDetail | null>(null);
  const [selected, setSelected] = useState("");
  const [operation, setOperation] = useState<Operation | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [interrupted, setInterrupted] = useState(false);
  const [board, setBoard] = useState<Service[] | null>(null);
  const [error, setError] = useState("");
  const [feedback, setFeedback] = useState("");
  const [busy, setBusy] = useState(false);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    if (!demo.session) return;
    const abort = new AbortController();
    const timer = window.setTimeout(() => {
      const values = new URLSearchParams({ search, offset: String(offset) });
      if (status) values.set("status", status);
      if (priority) values.set("priority", priority);
      void api<Tickets>(`tickets?${values}`, { signal: abort.signal }).then(setList)
        .catch((cause) => { if (!abort.signal.aborted) setError(errorMessage(cause)); });
    }, 180);
    return () => { abort.abort(); window.clearTimeout(timer); };
  }, [demo.session, search, status, priority, offset, version]);

  useEffect(() => {
    if (!demo.session || !selected) return;
    const abort = new AbortController();
    void api<TicketDetail>(`tickets/${selected}`, { signal: abort.signal }).then(setDetail)
      .catch((cause) => { if (!abort.signal.aborted) setError(errorMessage(cause)); });
    return () => abort.abort();
  }, [demo.session, selected, version]);

  useEffect(() => {
    if (!demo.session) return;
    const abort = new AbortController();
    void api<Pick<Conversation, "pending" | "interrupted">>("approvals/pending", { signal: abort.signal }).then((value) => {
      setPending(value.pending);
      setInterrupted(value.interrupted);
    }).catch((cause) => { if (!abort.signal.aborted) setError(errorMessage(cause)); });
    return () => abort.abort();
  }, [demo.session, version]);

  const refresh = useCallback(() => { setVersion((previous) => previous + 1); }, []);

  async function perform(path: string, body: object | undefined, decision = false) {
    setBusy(true);
    setError("");
    setFeedback("");
    try {
      const next = await api<Conversation>(path, { method: "POST", body });
      setPending(next.pending);
      setInterrupted(next.interrupted);
      setOperation(null);
      if (decision) setFeedback(next.turns.at(-1)?.answer ?? "Workflow updated.");
      refresh();
    } catch (cause) {
      setError(errorMessage(cause));
      refresh();
    } finally { setBusy(false); }
  }

  async function checkHealth() {
    setBusy(true);
    setError("");
    try { setBoard((await api<{ simulated: true; services: Service[] }>("service-health")).services); }
    catch (cause) { setError(errorMessage(cause)); }
    finally { setBusy(false); }
  }

  const locked = !demo.session || busy || Boolean(pending) || interrupted;
  const stats = [
    { icon: TicketCheck, label: "Total tickets", value: list?.total },
    { icon: Clock3, label: "Open", value: list && (list.status.Open ?? 0) },
    { icon: Activity, label: "High priority", value: list && (list.priority.High ?? 0) },
    { icon: CircleCheck, label: "Resolved or closed", value: list && ((list.status.Resolved ?? 0) + (list.status.Closed ?? 0)) },
  ];

  return <>
    <div className="page-heading"><div><h1>Operations Intelligence</h1><p>Track fictional support tickets, inspect audit history, and approve changes for your session.</p></div>
      <button className="button primary" disabled={locked} onClick={() => setOperation("create")}><Plus size={17} /> New ticket</button></div>
    <Notice message={error || demo.error} onRetry={() => { setError(""); demo.refresh(); refresh(); }} />
    {feedback && <div className="feedback" role="status">{feedback}</div>}
    {busy && <p className="working" role="status"><span className="spinner" /> Processing request…</p>}
    <div className="metrics">{stats.map(({ icon: Icon, label, value }) => <div className="panel metric" key={label}>
      <span><Icon size={17} /> {label}</span><strong>{value ?? "—"}</strong></div>)}</div>
    {pending && <Approval pending={pending} busy={busy} decide={(approved) => void perform(`approvals/${pending.action_id}`, { approved }, true)} />}
    {interrupted && <div className="notice"><span>A saved workflow was interrupted.</span>
      <button className="button secondary" disabled={busy} onClick={() => void perform("conversation/recover", undefined, true)}>Recover workflow</button></div>}
    {operation && <TicketForm key={`${operation}-${selected}`} operation={operation} ticket={detail} busy={busy}
      close={() => setOperation(null)} submit={(body) => void perform(`ticket-operations/${operation}`, body)} />}
    <div className="operations-grid">
      <section className="panel ticket-register"><div className="panel-heading"><div className="section-title"><ListFilter size={19} /><h2>Ticket register</h2></div>
        <button className="button secondary" onClick={refresh} disabled={!demo.session || busy}>Refresh</button></div>
        <div className="filters">
          <label className="search"><Search size={16} /><span className="sr-only">Search tickets</span><input placeholder="Search tickets" maxLength={100} value={search}
            onChange={(event) => { setSearch(event.target.value); setOffset(0); }} /></label>
          <label><span className="sr-only">Filter by status</span><select value={status} onChange={(event) => { setStatus(event.target.value); setOffset(0); }}>
            <option value="">All statuses</option>{statuses.map((item) => <option key={item}>{item}</option>)}</select></label>
          <label><span className="sr-only">Filter by priority</span><select value={priority} onChange={(event) => { setPriority(event.target.value); setOffset(0); }}>
            <option value="">All priorities</option>{priorities.map((item) => <option key={item}>{item}</option>)}</select></label>
        </div>
        <div className="table-scroll"><table><thead><tr><th>Ticket</th><th>Status</th><th>Priority</th></tr></thead>
          <tbody>{list?.records.map((ticket) => <tr key={ticket.ticket_id} className={ticket.ticket_id === selected ? "current-row" : ""}>
            <td><button className="table-link" onClick={() => { setSelected(ticket.ticket_id); setDetail(null); setOperation(null); }}
              disabled={busy}>{ticket.description}</button><small>{readable(ticket.issue_type)} · {ticket.ticket_id.slice(0, 12)}</small></td>
            <td><Tag value={ticket.status} /></td><td><Tag value={ticket.priority} /></td></tr>)}</tbody></table></div>
        {!list && !demo.error && !error && <p className="panel-message" role="status">Loading tickets…</p>}
        {list?.matched === 0 && <p className="panel-message">No tickets match these filters.</p>}
        {list && <div className="list-footer"><span>{list.matched} matching {list.matched === 1 ? "ticket" : "tickets"}</span>
          {list.matched > 25 && <div className="button-row"><button className="button secondary" disabled={!offset} onClick={() => setOffset(offset - 25)}>Previous</button>
            <button className="button secondary" disabled={offset + 25 >= list.matched} onClick={() => setOffset(offset + 25)}>Next</button></div>}</div>}
      </section>
      <aside className="stack"><section className="panel side-card"><div className="section-title"><Activity size={19} /><h2>Service health</h2></div>
        <p>Simulated status from the demo MCP service.</p>
        {board && <ul className="health-list">{board.map((item) => <li key={item.system}><strong>{item.system}</strong><Tag value={item.status} /></li>)}</ul>}
        <button className="button secondary" onClick={() => void checkHealth()} disabled={!demo.session || busy}>{board ? "Refresh service health" : "Check service health"}</button>
      </section></aside>
    </div>
    {selected && !detail && !error && <p className="working" role="status">Loading ticket details…</p>}
    {detail && <section className="panel ticket-detail"><div className="panel-heading"><div><h2>{detail.description}</h2><small>{detail.ticket_id}</small></div>
      <div className="button-row"><button className="button secondary" disabled={locked} onClick={() => setOperation("update")}>Update</button>
        <button className="button secondary" disabled={locked || ["Resolved", "Closed"].includes(detail.status)} onClick={() => setOperation("escalate")}>Escalate</button></div></div>
      <div className="table-scroll"><table><thead><tr><th>Audit event</th><th>Change</th><th>Recorded</th></tr></thead><tbody>
        {detail.audit_history.map((event) => <tr key={event.event_id}><td>{readable(event.event)}</td><td>
          {event.details.before ? changes(event.details.before, event.details.after) : `${event.details.after.status}, ${event.details.after.priority}`}
          {event.details.reason && <small>{event.details.reason}</small>}</td><td>{date(event.occurred_at)}</td></tr>)}
      </tbody></table></div>
      {detail.resolution_details && <p className="panel-message">Resolution · {detail.resolution_details}</p>}
    </section>}
  </>;
}

function changes(before: Ticket, after: Ticket) {
  const fields = ["status", "priority", "issue_type", "description", "resolution_details"] as const;
  return fields.filter((key) => before[key] !== after[key]).map((key) => `${readable(key)}: ${after[key] || "Cleared"}`).join(" · ") || "No field change";
}

function Tag({ value }: { value: string }) {
  return <span className={`tag ${value.startsWith("Degraded") || value === "High" || value === "Escalated" ? "warm" :
    ["Resolved", "Healthy", "Low"].includes(value) ? "green" : ""}`}>{value}</span>;
}

function TicketForm({ operation, ticket, busy, close, submit }: {
  operation: Operation; ticket: TicketDetail | null; busy: boolean; close: () => void; submit: (value: object) => void;
}) {
  const update = operation === "update";
  return <form className="panel side-card ticket-form" onSubmit={(event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget)) as Record<string, string>;
    if (operation !== "create" && ticket) values.ticket_id = ticket.ticket_id;
    for (const key of Object.keys(values)) if (!values[key] && key !== "resolution_details") delete values[key];
    submit(values);
  }}>
    <h2>{readable(operation)} ticket</h2>
    {operation === "escalate" ? <label>Reason<textarea name="reason" maxLength={1000} required rows={2} /></label> :
      <div className="form-grid">
        <label>Description<input name="description" maxLength={1000} defaultValue={update ? ticket?.description : ""} required /></label>
        <label>Category<input name="issue_type" maxLength={64} pattern="[A-Za-z][A-Za-z0-9_]{0,63}" placeholder="e.g. access" defaultValue={update ? ticket?.issue_type : ""} required /></label>
        <label>Priority<select name="priority" defaultValue={update ? ticket?.priority : "Medium"}>{priorities.map((item) => <option key={item}>{item}</option>)}</select></label>
        {update && <><label>Status<select name="status" defaultValue={ticket?.status}>{statuses.map((item) => <option key={item}>{item}</option>)}</select></label>
          <label>Resolution details<input name="resolution_details" maxLength={1000} defaultValue={ticket?.resolution_details} /></label></>}
      </div>}
    <div className="button-row"><button className="button primary" disabled={busy}>Request approval</button>
      <button type="button" className="button secondary" onClick={close} disabled={busy}>Cancel</button></div>
  </form>;
}
