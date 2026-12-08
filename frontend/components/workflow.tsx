"use client";

import { FileText, GitBranch, ShieldCheck } from "lucide-react";
import { readable, type Pending, type Turn } from "@/lib/api";

export function Approval({ pending, busy, decide }: { pending: Pending; busy: boolean; decide: (approved: boolean) => void }) {
  return <section className="approval" aria-label="Pending approval">
    <div className="section-title"><ShieldCheck size={20} /><h2>Approval required</h2></div>
    <p>{pending.message || readable(pending.tool)}</p>
    <dl className="approval-fields">{Object.entries(pending.arguments).map(([key, value]) =>
      <div key={key}><dt>{readable(key)}</dt><dd>{value || "Empty"}</dd></div>)}</dl>
    <div className="button-row"><button className="button primary" disabled={busy} onClick={() => decide(true)}>Approve</button>
      <button className="button secondary" disabled={busy} onClick={() => decide(false)}>Reject</button></div>
  </section>;
}

export function TurnCard({ turn }: { turn: Turn }) {
  return <article className="turn">
    <div className="user-turn"><span>You</span><p>{turn.query}</p></div>
    <div className="answer"><strong>Copilot</strong><p>{turn.answer}</p>
      {turn.citations.length > 0 && <details className="expand" open>
        <summary><FileText size={16} /> Sources <span className="count">{turn.citations.length}</span></summary>
        <div className="source-list">{turn.citations.map((item) => <div className="source" key={item.citation}>
          <strong>{item.section || item.source}</strong><small>{item.source}{item.page ? ` · Page ${item.page}` : ""} · {item.citation}</small>
          {item.excerpt && <blockquote>{item.excerpt}</blockquote>}
        </div>)}</div>
      </details>}
      {turn.trace.length > 0 && <details className="expand">
        <summary><GitBranch size={16} /> Agent trace <span className="count">{turn.trace.length}</span></summary>
        <ol className="trace-list">{turn.trace.map((step, index) => <li key={`${step.agent}-${index}`}>
          <div><strong>{step.agent.replace(/([a-z])([A-Z])/g, "$1 $2")}</strong><small>{step.selected_tools.map(readable).join(", ") || "Workflow"}</small></div>
          <span>{readable(step.tool_outcome)} · {Math.round(step.latency_ms)} ms</span>
        </li>)}</ol>
      </details>}
    </div>
  </article>;
}
