import { isIP } from "node:net";
import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";
export const maxDuration = 120;

const name = "copilot_demo";
const noStore = { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" };
const routes = {
  GET: /^(?:session|conversation|approvals\/pending|tickets(?:\/TCK-[0-9A-F]{8,32})?|service-health|evaluations\/(?:(?:holdout|development)\/(?:mock|groq)(?:\/(?:json|csv|aggregate))?|historical(?:\/(?:json|csv))?)|health\/(?:live|ready))$/,
  POST: /^(?:sessions|chat|conversation\/recover|approvals\/[a-f0-9]{64}|ticket-operations\/(?:create|update|escalate))$/,
};

function problem(status: number, code: string, message: string) {
  return NextResponse.json({ code, message }, { status, headers: noStore });
}

async function readBody(request: NextRequest): Promise<Uint8Array<ArrayBuffer> | undefined> {
  if (!request.body) return undefined;
  const buffer = new Uint8Array(16384);
  const reader = request.body.getReader();
  let size = 0;
  while (true) {
    const { value, done } = await reader.read();
    if (done) return buffer.slice(0, size);
    if (size + value.length > buffer.length) {
      await reader.cancel();
      throw new RangeError();
    }
    buffer.set(value, size);
    size += value.length;
  }
}

async function forward(request: NextRequest, path: string[], method: "GET" | "POST") {
  const endpoint = path.join("/");
  if (!routes[method].test(endpoint)) return problem(404, "not_found", "The demo endpoint was not found.");
  // Next can normalize the internal URL hostname to localhost, including for loopback IP requests.
  const host = request.headers.get("host")?.toLowerCase();
  const protocol = process.env.VERCEL ? "https:" : request.nextUrl.protocol;
  if (method === "POST" && (!host || request.headers.get("origin") !== `${protocol}//${host}`)) {
    return problem(403, "invalid_origin", "Submit this request from the demo website.");
  }
  const secret = process.env.DEMO_PROXY_SECRET;
  let backend: URL;
  try {
    backend = new URL(process.env.DEMO_BACKEND_URL ?? "");
    if (!secret || secret.length < 32 || backend.username || backend.password ||
        !(backend.protocol === "https:" || (!process.env.VERCEL && backend.protocol === "http:" &&
         ["127.0.0.1", "localhost"].includes(backend.hostname)))) throw new Error();
  } catch {
    return problem(503, "backend_unconfigured", "The demo backend is not configured.");
  }

  let body: Uint8Array<ArrayBuffer> | undefined;
  try {
    body = method === "POST" ? await readBody(request) : undefined;
  } catch {
    return problem(413, "body_too_large", "The request exceeds the allowed size.");
  }
  const client = process.env.VERCEL ? request.headers.get("x-vercel-forwarded-for")?.trim() : "127.0.0.1";
  if (!client || !isIP(client)) return problem(400, "invalid_client", "The client address could not be verified.");
  const headers = new Headers({ "x-demo-proxy-key": secret, "x-demo-client-ip": client });
  const token = request.cookies.get(name)?.value;
  if (token && /^[A-Za-z0-9_-]{43}$/.test(token)) headers.set("Authorization", `Bearer ${token}`);
  if (body?.length) {
    if (request.headers.get("content-type")?.split(";")[0] !== "application/json") {
      return problem(415, "invalid_content_type", "Submit JSON for this request.");
    }
    headers.set("Content-Type", "application/json");
  }

  const target = new URL(endpoint.startsWith("health/") ? `/${endpoint}` : `/v1/${endpoint}`, backend);
  target.search = request.nextUrl.search;
  try {
    const response = await fetch(target, {
      method, body: body?.length ? body : undefined, headers, cache: "no-store",
      redirect: "error", signal: AbortSignal.timeout(110_000),
    });
    if (endpoint === "sessions" && response.ok) {
      const data = await response.json();
      const result = NextResponse.json({ provider: data.provider, retrieval_mode: data.retrieval_mode },
        { status: response.status, headers: noStore });
      if (data.token) result.cookies.set(name, data.token, {
        httpOnly: true, secure: Boolean(process.env.VERCEL) || request.nextUrl.protocol === "https:",
        sameSite: "strict", path: "/", maxAge: data.expires_in,
      });
      return result;
    }
    const outgoing = new Headers(noStore);
    for (const key of ["Content-Type", "Content-Disposition", "Retry-After"]) {
      const value = response.headers.get(key);
      if (value) outgoing.set(key, value);
    }
    return new Response(response.body, { status: response.status, headers: outgoing });
  } catch (error) {
    if (error instanceof Error && error.name === "TimeoutError") {
      return problem(504, "request_timeout", "The backend timed out. Refresh saved activity before retrying.");
    }
    return problem(502, "backend_unreachable", "The demo backend is temporarily unreachable.");
  }
}

type Context = { params: Promise<{ path: string[] }> };
export async function GET(request: NextRequest, context: Context) {
  return forward(request, (await context.params).path, "GET");
}
export async function POST(request: NextRequest, context: Context) {
  return forward(request, (await context.params).path, "POST");
}
