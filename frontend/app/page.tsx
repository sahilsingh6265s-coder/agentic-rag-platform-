"use client";

import { BookOpen, CircleHelp, GitBranch, Send, Sparkles } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Notice, useDemo } from "@/components/shell";
import { Approval, TurnCard } from "@/components/workflow";
import { api, errorMessage, modes, type Conversation, type Mode } from "@/lib/api";

const examples = [
  { title: "VPN troubleshooting", prompt: "How do I troubleshoot a VPN connection?", icon: CircleHelp },
  { title: "Password policy", prompt: "What are the company password requirements?", icon: BookOpen },
  { title: "Escalation process", prompt: "When should I escalate a support incident?", icon: GitBranch },
];

export default function Copilot() {
  const demo = useDemo();
  const [history, setHistory] = useState<Conversation | null>(null);
  const [mode, setMode] = useState<Mode>("hybrid");
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const text = useRef<HTMLTextAreaElement>(null);
  const thread = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!demo.session) return;
    const controller = new AbortController();
    setMode(demo.session.retrieval_mode);
    void api<Conversation>("conversation", { signal: controller.signal }).then(setHistory)
      .catch((cause) => { if (!controller.signal.aborted) setError(errorMessage(cause)); });
    return () => controller.abort();
  }, [demo.session]);

  useEffect(() => {
    if (thread.current) thread.current.scrollTop = thread.current.scrollHeight;
  }, [history, busy]);

  async function perform(path: string, body?: object, clear = false) {
    setBusy(true);
    setError("");
    try {
      setHistory(await api<Conversation>(path, { method: "POST", body }));
      if (clear) setQuery("");
      return;
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  }

  const locked = !demo.session || !history || busy || Boolean(history.pending || history.interrupted);
  function send() {
    if (query.trim() && !locked) void perform("chat", { query, retrieval_mode: mode }, true);
  }

  return <>
    <div className="page-heading"><div><h1>Enterprise AI Copilot</h1><p>Ask an IT support question, inspect the evidence, or review a ticket request.</p></div>
      <button className="button secondary" onClick={() => { setError(""); demo.refresh(); }} disabled={demo.loading || busy}>Refresh history</button></div>
    <Notice message={error || demo.error} />
    <div className="copilot-grid">
      <section className="panel conversation" aria-label="Conversation">
        <div className="panel-heading"><div className="section-title"><MessagesIcon /><h2>Conversation</h2></div>
          <span className="muted">{history?.turns.length ? `${history.turns.length} saved ${history.turns.length === 1 ? "turn" : "turns"}` : "Private session"}</span></div>
        <div className="thread" ref={thread}>
          {!history?.turns.length && !history?.pending && <div className="chat-empty">
            <span className="spark"><Sparkles size={29} /></span>
            <h2>How can I help?</h2><p>Explore fictional IT policies and runbooks with source-backed answers.</p>
            <div className="examples">{examples.map(({ title, prompt, icon: Icon }) => <button key={title}
              className="example" disabled={locked} onClick={() => { setQuery(prompt); text.current?.focus(); }}>
              <Icon size={17} /><span><strong>{title}</strong><small>{prompt}</small></span></button>)}</div>
          </div>}
          {history?.turns.map((turn, index) => <TurnCard turn={turn} key={index} />)}
          {history?.pending && <Approval pending={history.pending} busy={busy}
            decide={(approved) => void perform(`approvals/${history.pending?.action_id}`, { approved })} />}
          {history?.interrupted && <div className="notice"><span>A saved workflow was interrupted.</span>
            <button className="button secondary" disabled={busy} onClick={() => void perform("conversation/recover")}>Recover workflow</button></div>}
          {busy && <p className="working" role="status"><span className="spinner" /> Processing request…</p>}
          {demo.loading && !history && <p className="working" role="status"><span className="spinner" /> Opening demo session…</p>}
        </div>
        <form className="composer" onSubmit={(event) => { event.preventDefault(); send(); }}>
          <label className="sr-only" htmlFor="query">IT support question</label>
          <div className="input-row"><textarea id="query" ref={text} maxLength={2000} rows={2} value={query}
            onChange={(event) => setQuery(event.target.value)} disabled={locked} placeholder="Ask about an IT policy or runbook…"
            onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); send(); } }} />
            <button type="submit" className="button primary" disabled={locked || !query.trim()}><Send size={16} /> Send</button></div>
          <div className="composer-foot"><span>Enter to send · Shift+Enter for a new line</span><span>{query.length}/2000</span></div>
        </form>
      </section>
      <aside className="stack">
        <section className="panel side-card"><h2>Retrieval mode</h2><fieldset disabled={locked} className="mode-options">
          <legend className="sr-only">Retrieval mode</legend>
          {(Object.entries(modes) as [Mode, string][]).map(([value, label]) => <label key={value} className={mode === value ? "selected" : ""}>
            <input type="radio" name="mode" value={value} checked={mode === value} onChange={() => setMode(value)} />
            <span><strong>{label}</strong><small>{{ tfidf: "Rank by keyword relevance", semantic: "Rank by embedding similarity", hybrid: "Combine BM25 and embedding ranks" }[value]}</small></span>
          </label>)}
        </fieldset></section>
        <section className="panel side-card"><div className="section-title"><GitBranch size={19} /><h2>Ticket approvals</h2></div>
          <p>{demo.session?.provider === "groq" ? "Review a proposed ticket change before it is applied." : "Mock chat answers knowledge questions. Use Operations to request an approved ticket change."}</p>
          <Link href="/operations" className="text-link">Open Operations</Link></section>
      </aside>
    </div>
  </>;
}

function MessagesIcon() { return <span className="section-icon"><Sparkles size={17} /></span>; }
