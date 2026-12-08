export type Mode = "tfidf" | "semantic" | "hybrid";
export type Provider = "mock" | "groq";
export type Session = { provider: Provider; retrieval_mode: Mode };
export const modes: Record<Mode, string> = { tfidf: "TF-IDF", semantic: "Semantic", hybrid: "Hybrid" };
export type Pending = { tool: string; arguments: Record<string, string>; action_id: string; message: string; query: string };
export type Citation = { citation: string; source: string; page: number | null; section: string | null; excerpt: string | null };
export type Trace = { agent: string; selected_tools: string[]; tool_outcome: string; latency_ms: number };
export type Turn = { query: string; answer: string; citations: Citation[]; trace: Trace[] };
export type Conversation = { turns: Turn[]; pending: Pending | null; interrupted: boolean };
export const statuses = ["Open", "In Progress", "Escalated", "Resolved", "Closed"] as const;
export const priorities = ["Low", "Medium", "High"] as const;
export type Ticket = {
  ticket_id: string; description: string; issue_type: string; status: typeof statuses[number];
  priority: typeof priorities[number]; created_at: string; updated_at: string; resolution_details: string;
};
export type TicketDetail = Ticket & { audit_history: {
  event_id: number; occurred_at: string; event: string;
  details: { before: Ticket | null; after: Ticket; reason: string | null };
}[] };
export type Tickets = {
  records: Ticket[]; total: number; matched: number;
  status: Record<string, number>; priority: Record<string, number>;
  categories: Record<string, number>; created_by_day: Record<string, number>;
};

export class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly code: string) { super(message); }
}

export async function api<T>(path: string, { method = "GET", body, signal }: {
  method?: "GET" | "POST"; body?: object; signal?: AbortSignal;
} = {}): Promise<T> {
  const response = await fetch(`/api/demo/${path}`, {
    method, signal, cache: "no-store", headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) {
    const info = await response.json().catch(() => ({}));
    throw new ApiError(info.message ?? "The demo could not finish the request.", response.status, info.code ?? "unknown");
  }
  return response.json();
}

export function readable(value: string) {
  return value.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());
}

export function errorMessage(value: unknown) {
  return value instanceof ApiError ? value.message : "The connection was interrupted. Refresh to check saved activity.";
}
