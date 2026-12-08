"use client";

import { Activity, ChartNoAxesCombined, Github, Layers3, LockKeyhole, MessagesSquare, TicketCheck } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { api, ApiError, errorMessage, type Session } from "@/lib/api";

const links = [
  { href: "/", label: "AI Copilot", icon: MessagesSquare },
  { href: "/operations", label: "Operations", icon: TicketCheck },
  { href: "/evaluation", label: "Evaluation", icon: ChartNoAxesCombined },
];

const Demo = createContext<{ session: Session | null; loading: boolean; error: string; refresh: () => void }>({
  session: null, loading: true, error: "", refresh: () => {},
});
export const useDemo = () => useContext(Demo);

export function Shell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const request = useRef<Promise<Session> | null>(null);
  const refresh = useCallback(() => {
    if (request.current) return;
    setLoading(true);
    setError("");
    request.current = api<Session>("session").catch((cause) => {
      if (cause instanceof ApiError && cause.code === "session_required") {
        return api<Session>("sessions", { method: "POST" });
      }
      throw cause;
    });
    void request.current.then(setSession).catch((cause) => {
      setSession(null);
      setError(errorMessage(cause));
    }).finally(() => {
      request.current = null;
      setLoading(false);
    });
  }, []);
  useEffect(() => { if (pathname !== "/evaluation") refresh(); }, [pathname, refresh]);
  const current = links.find((item) => item.href === pathname);

  return <Demo.Provider value={{ session, loading, error, refresh }}>
    <div className="workspace">
      <aside className="sidebar">
        <Link className="brand" href="/" aria-label="Enterprise Copilot home"><span className="brand-mark"><Layers3 size={21} /></span><span>Enterprise Copilot<small>IT SUPPORT WORKSPACE</small></span></Link>
        <nav aria-label="Workspace" className="nav">
          <div className="nav-label">WORKSPACE</div>
          {links.map(({ href, label, icon: Icon }) => <Link key={href} className="nav-item" href={href}
            aria-current={href === pathname ? "page" : undefined}><Icon size={18} />{label}</Link>)}
        </nav>
        <div className="side-footer">
          <div className="privacy-note"><LockKeyhole size={17} /><div><strong>Private demo session</strong><p>Use fictional details only.</p></div></div>
          <a href="https://github.com/sahilsingh6265s-coder/agentic-rag-platform-" target="_blank" rel="noreferrer"><Github size={16} /> Source repository</a>
        </div>
      </aside>
      <div className="stage">
        <header className="topbar"><div className="crumb"><span>Workspace</span><span>/</span><strong>{current?.label ?? "Enterprise Copilot"}</strong></div>
          {session && <span className="mode-badge"><Activity size={14} />{session.provider === "mock" ? "Mock mode" : "Live Groq"}</span>}
        </header>
        <main className="content" id="main">{children}</main>
      </div>
    </div>
  </Demo.Provider>;
}

export function Notice({ message, onRetry }: { message: string; onRetry?: () => void }) {
  if (!message) return null;
  return <div className="notice" role="alert"><span>{message}</span>{onRetry && <button className="button secondary" onClick={onRetry}>Retry</button>}</div>;
}
