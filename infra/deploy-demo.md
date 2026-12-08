# Recruiter demo deployment

## Compatibility audit

| Component | Finding |
| --- | --- |
| Streamlit | Each tab holds a WebSocket and in-process session state. Vercel supports WebSockets, but connections close at the function deadline and reconnects can land on another instance. Keep the existing CLI and Streamlit workbench for local use. The Vercel frontend uses HTTP through Next.js route handlers. [Streamlit architecture](https://docs.streamlit.io/develop/concepts/architecture/architecture) [Vercel WebSockets](https://vercel.com/docs/functions/websockets) |
| FastAPI and Vercel | Vercel supports FastAPI as a function. The standard Python function bundle limit is 500 MB uncompressed, and Vercel also documents a larger-bundle beta for eligible projects. Functions have a read-only filesystem and temporary `/tmp` scratch space. The demo requires a persistent volume and a regular process for its Python worker. [FastAPI on Vercel](https://vercel.com/docs/frameworks/backend/fastapi) [Function limits](https://vercel.com/docs/functions/limitations) [Filesystem](https://vercel.com/docs/functions/runtimes) |
| PyTorch, Sentence Transformers and FAISS | Native CPU wheels and MiniLM weights affect bundle size, cold starts, and memory. The Linux container installs CPU-only PyTorch, downloads a pinned model revision, then builds the FAISS index during the image build. Runtime queries use those cached files with Hugging Face offline mode enabled. BM25 and TF-IDF reuse the existing corpus. |
| SQLite and LangGraph | The session token registry, workspace preferences, checkpoints, ticket records, and durable idempotency log require a single backend replica with a persistent disk. Production startup requires the state directory to be a mount point. Keep the mount across deployments and back up the entire state directory using disk snapshots or SQLite-safe backups. |
| MCP stdio | FastAPI calls the same MCP client, which spawns the bundled Python tool server using the current interpreter and waits for it to finish. The child receives the visitor's namespace. For mutations it also receives approval bound to the exact tool arguments and a durable operation key. The container supplies a normal Linux process tree with `tini` as init. |

## Backend alternatives and costs

Prices are in USD per month, before taxes and live Groq usage. Figures are estimates using public prices as of December 8, 2026.

| Host | Estimated cost | Fit |
| --- | --- | --- |
| Vercel Hobby | $0 within Hobby allowances | Hosts the personal, non-commercial Next.js demo and its HTTP gateway. [Vercel Hobby](https://vercel.com/docs/plans/hobby) |
| Railway Hobby | $5 minimum including $5 of usage. About $8–$15 for a lightly used, always-on example averaging 0.75–1.25 GB RAM and 0.02–0.10 vCPU, plus volume and egress. | Lower-cost Docker option. Attach a volume at `/var/lib/copilot`. Use one replica. The Free plan is capped at 0.5 GB RAM. [Railway pricing](https://docs.railway.com/pricing/plans) [Railway volumes](https://docs.railway.com/volumes/reference) |
| Render Standard with disk | About $25.25 for 2 GB RAM and a 1 GB persistent disk. | Predictable Docker option with more memory than the 512 MB Starter instance. Free web services spin down and cannot attach persistent disks. [Render Docker pricing](https://render.com/hosting/docker) [Render disk pricing](https://render.com/articles/how-much-does-cloud-application-hosting-cost-for-small-businesses) [Render free tier](https://render.com/docs/free) |

The Railway figure is an illustration using published unit prices. Measure actual peak RSS and typical usage on the selected host. For semantic and hybrid, start with capacity for at least 2 GB and a single heavy request at a time. Keep Mock mode for a credential-free demo and assess Groq cost separately if you enable live inference.

### A zero-cost option for a low-traffic demo

Vercel Hobby can serve the frontend. An Oracle Cloud Always Free Ampere A1 VM in the account's home region can run the same backend with a persistent block volume. Oracle publishes an allowance equivalent to 2 OCPUs and 12 GB of RAM on its free tenancy and 200 GB of block storage shared with boot disks. Capacity varies by region, and Oracle may reclaim idle instances. Account verification can require a card. [Vercel Hobby](https://vercel.com/docs/plans/hobby) [Oracle Always Free resources](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) [Oracle account verification](https://www.oracle.com/cloud/free/)

Build for `linux/arm64` on Ampere. The Python 3.13 CPU dependency set resolved for ARM64 as well as AMD64. The image and restart tests still need to run on the selected host. Keep one backend worker and mount the block disk at `/var/lib/copilot`. Give the backend a stable HTTPS URL through a reverse proxy and a trusted certificate, or use Tailscale Funnel from the host. Funnel can also serve a backend running on an existing always-on machine with a persistent local disk. In either case, route only the FastAPI port and keep its existing shared gateway secret, visitor boundaries, and approvals. [Tailscale Funnel](https://tailscale.com/docs/use-cases/application-testing/share-local-dev-server-with-internet)

Set `DEMO_PROVIDER=groq` and store a Groq Free account key on the backend to keep live `openai/gpt-oss-120b` inference. Stay within the model and account limits and start with a low `DEMO_DAILY_WORK_LIMIT`. A single interaction can make several provider requests. Free-tier capacity, inference quotas, and host availability make this a conditional $0 configuration. [GroqCloud pricing](https://groq.com/pricing) [Groq rate limits](https://console.groq.com/docs/rate-limits)

## Environment variables

| Where | Variable | Value |
| --- | --- | --- |
| Both services | `DEMO_PROXY_SECRET` | Required. Use the same random ASCII secret of at least 32 characters. Keep it server-side on both services. |
| Vercel | `DEMO_BACKEND_URL` | Required. The HTTPS origin of the backend container. For local development use `http://127.0.0.1:8000`. |
| Vercel | `VERCEL` | Vercel supplies this system variable. Keep automatic exposure of system environment variables enabled so the gateway uses the Vercel-provided client IP and HTTPS cookies. |
| Backend | `DEMO_STATE_DIR`, `DEMO_PUBLIC` | The image defaults to `/var/lib/copilot` and `1`. Mount a persistent volume there. Local bare Uvicorn defaults to `.demo_state` and local mode. |
| Backend | `DEMO_PROVIDER`, `DEMO_RETRIEVAL_MODE` | Defaults are `mock` and `hybrid` for new sessions. Retrieval also accepts `tfidf` and `semantic`. Existing visitors retain the settings in their checkpoint workspace. |
| Backend | `GROQ_API_KEY` | Required only with `DEMO_PROVIDER=groq`. Store it exclusively on the backend. |
| Backend | `DEMO_TIMEOUT_SECONDS`, `DEMO_DAILY_WORK_LIMIT` | Optional. Defaults are 90 seconds for an HTTP workflow response and 200 heavy requests per UTC day across the demo. The timeout can be at most 105 seconds so the gateway can report it. |
| Backend | `MCP_TIMEOUT_SECONDS`, `LLM_TIMEOUT_SECONDS` | Optional. The image defaults to 35 and 12 seconds. The existing provider retries and step limits still apply. |
| Backend host | `PORT` | Supplied by the host when available. The container defaults to 8000. |

`RAG_EMBEDDING_MODEL`, `RAG_INDEX_DIR`, `HF_HUB_OFFLINE`, and `TRANSFORMERS_OFFLINE` are set in the image for the baked model and index. For local development these can follow the existing retriever options. `WEB_REPORTS_DIR` optionally selects an alternate directory of benchmark artifacts. The public database paths are created under `DEMO_STATE_DIR` and use dedicated `demo-*.sqlite` filenames.

## Container and publish procedure

From the repository root, build a Linux image and run it against a fresh named volume. Use `linux/arm64` in place of `linux/amd64` for an Ampere backend. Set `DEMO_PROXY_SECRET` in the terminal first. Docker forwards the variable by name.

```powershell
docker build --platform linux/amd64 -t enterprise-copilot-api .
docker volume create copilot-demo-state
docker run --rm -p 127.0.0.1:8000:8000 --env DEMO_PROXY_SECRET --mount source=copilot-demo-state,target=/var/lib/copilot enterprise-copilot-api
```

1. On the approved backend host, use this Dockerfile or a built image. Mount a new persistent disk at `/var/lib/copilot`, keep one instance, set `DEMO_PROXY_SECRET`, and configure `/health/ready` as the health check. Create a public HTTPS endpoint for the gateway. Browser access is through the Vercel origin. The backend health endpoints are public and return only readiness or liveness.
2. Open the HTTPS `/health/ready` endpoint and confirm `{"status":"ready"}`. Use a separate volume and secret for preview if preview traffic should have independent state or quotas.
3. Set the Vercel project root to `frontend` for a Git connection, or deploy directly from `frontend` with the Vercel CLI. Select Next.js and enable Fluid Compute. Add `DEMO_PROXY_SECRET` and `DEMO_BACKEND_URL` to Production in the Vercel project's settings. The gateway checks `Origin` on writes, sends the server-to-server secret to FastAPI, and uses Vercel's trusted client IP header for rate limits. [Vercel project configuration](https://vercel.com/docs/project-configuration/project-settings) [Environment variables](https://vercel.com/docs/environment-variables) [Request headers](https://vercel.com/docs/headers/request-headers)

```powershell
cd frontend
npx.cmd vercel whoami
npx.cmd vercel link
npx.cmd vercel --prod
```

4. Open the production URL in an unauthenticated browser. Check `/api/demo/health/ready` on that origin and run the Playwright suite with `E2E_BASE_URL` set to the public URL. Ask a Hybrid question and inspect its citation, reload a pending ticket approval, approve it once, and check a second browser cannot see it. Confirm a ticket and its audit are present after restarting the backend with the same disk. Open both benchmark splits and download the CSV before sharing the URL.

## API and operational limits

The same-origin frontend routes are under `/api/demo/`. The Python routes below are under `/v1/` except health probes. FastAPI requires the gateway key on `/v1/` and a visitor bearer token on private routes. The gateway keeps the bearer token in a Secure, HttpOnly, SameSite=Strict cookie in production. API data is sent with `Cache-Control: no-store`.

| Purpose | FastAPI route |
| --- | --- |
| New or current session | `POST /v1/sessions`, `GET /v1/session` |
| Chat, saved turns, recovery | `POST /v1/chat`, `GET /v1/conversation`, `POST /v1/conversation/recover` |
| Approvals | `GET /v1/approvals/pending`, `POST /v1/approvals/{action_id}` with `{"approved": true}` or `false` |
| Ticket search and statistics, audit details | `GET /v1/tickets`, `GET /v1/tickets/{ticket_id}` |
| Queue a ticket change | `POST /v1/ticket-operations/{create,update,escalate}` |
| Simulated service status | `GET /v1/service-health` |
| Benchmark data and downloads | `GET /v1/evaluations/{split}/{provider}` and its `json`, `csv`, or `aggregate` subpath. `GET /v1/evaluations/historical` for the earlier chunk-ranked baseline. |
| App checks | `GET /health/live`, `GET /health/ready` |

- Cookies and credentials expire after seven days. The volume retains demo records after expiry until an operator rotates it. Sessions contain fictional demo data and visitor-submitted text in SQLite plaintext. Keep the volume private and enter only fictional details.
- Each visitor receives a fresh copy of the fictional starter tickets. Searches, statistics, audit details, pending approvals, and conversations come from that visitor's storage scope. Double submission of the same approval is rejected, and replay of an already-executed LangGraph action uses the ticket store's durable idempotency key.
- Requests are capped at 16 KiB, chat at 2,000 characters, and ticket descriptions, reasons, and resolution text at 1,000 characters. The persistent rate buckets cover client IP, visitor, and global workflow activity. One heavy request runs at a time. Busy requests return 503. Rate-limited requests return 429 with `Retry-After`. A 504 response can arrive while the workflow is finishing. Refresh history or the ticket register before retrying it.
- Mock chat uses deterministic answers and a knowledge-only planner. The structured ticket forms exercise real approvals in either provider mode. Live Groq report selections show an unavailable state until the corresponding versioned report artifacts are supplied.
- The committed benchmarks measure a synthetic dataset. The human review and live Groq benchmark results remain unmeasured in the supplied artifacts. The AWS Lambda template, CLI, and Streamlit app continue to use their existing paths.
