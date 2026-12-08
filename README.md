# Enterprise Agentic RAG Platform

An IT support workbench with a Next.js recruiter demo, a three-page Streamlit app, and a CLI. It combines **LangGraph**, retrieval over fictional enterprise policies, **MCP over local stdio**, and human-approved ticket actions backed by SQLite.

## Next.js recruiter demo

The web demo uses a three-page Next.js frontend and a FastAPI service. **Copilot** shows grounded answers, source excerpts, traces, and pending approvals. **Operations** shows the visitor's SQLite tickets and audit history, with a separately labelled simulated health panel. **Evaluation** reads the versioned JSON and CSV benchmark artifacts, including the development and holdout splits. The published benchmark uses a fictional corpus.

```text
Browser -> Next.js pages + same-origin API gateway (Vercel)
                  -> FastAPI container, one worker
                       -> existing ApplicationService and LangGraph
                       -> MCP stdio tools -> RAG and simulated service health
                       -> mounted SQLite volume -> sessions, checkpoints, tickets and audit
                       -> versioned evaluation artifacts
```

### Run locally

Use Python 3.13 and Node.js 22 or newer, from the repository root. These commands use the short-path virtual environment described below. If it does not exist, create it first with `py -3.13 -m venv (Join-Path $env:TEMP 'agentic-rag-platform-venv')`.
Generate a shared local secret once with `py -3.13 -c "import secrets; print(secrets.token_urlsafe(32))"` and use that value in both terminal prompts.

```powershell
$python = Join-Path $env:TEMP 'agentic-rag-platform-venv\Scripts\python.exe'
& $python -m pip install -r requirements.txt -r requirements-api.txt
& $python src/rag/index_documents.py --mode hybrid
$env:DEMO_PROXY_SECRET = Read-Host 'Demo proxy secret'
& $python -m uvicorn src.application.api:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

In a second terminal, set `DEMO_PROXY_SECRET` to the same value. For a persistent local setup, add the secret to the backend's ignored root `.env` and to `frontend/.env.local`. Use `frontend/.env.example` for the frontend configuration.

```powershell
cd frontend
$env:DEMO_PROXY_SECRET = Read-Host 'Demo proxy secret'
$env:DEMO_BACKEND_URL = 'http://127.0.0.1:8000'
npm.cmd ci
npm.cmd run dev -- --hostname 127.0.0.1
```

Open `http://127.0.0.1:3000`. Mock mode needs no Groq key. On the backend, set `DEMO_PROVIDER=groq` and `GROQ_API_KEY` to enable live inference for new sessions. The existing benchmark files still show the provider that produced them. Use `DEMO_RETRIEVAL_MODE=tfidf` to start new visitors in lexical mode while the model downloads for semantic and hybrid queries.

### Screenshots

| Enterprise AI Copilot | Operations Intelligence | AI Evaluation Analytics |
| --- | --- | --- |
| [![Copilot conversation with source citations](reports/phase7/screenshots/ai-copilot.png)](reports/phase7/screenshots/ai-copilot.png) | [![Ticket register and simulated service health](reports/phase7/screenshots/operations-intelligence.png)](reports/phase7/screenshots/operations-intelligence.png) | [![Holdout retrieval metrics and comparison chart](reports/phase7/screenshots/ai-evaluation-analytics.png)](reports/phase7/screenshots/ai-evaluation-analytics.png) |

### Tests and hosting

```powershell
& $python -m pytest -q
cd frontend
npm.cmd run build
npx.cmd playwright install chromium
npm.cmd run test:e2e
```

The browser tests need the running frontend and backend from the local setup in Mock mode. Set `E2E_BASE_URL` for a different frontend address or `E2E_BROWSER_CHANNEL=chrome` to use an installed Chrome browser. See the [deployment and compatibility guide](infra/deploy-demo.md) for environment variables, container setup, estimated costs, and public smoke tests. This branch has been verified locally. A deployed backend with a persistent volume and an authenticated Vercel project are required to publish the working public demo.

## The problem it solves
The assistant answers policy questions with citations, checks simulated service health, and creates or updates support tickets after explicit approval. The workbench also shows session-scoped operations data and offline retrieval, grounding, workflow, and security results.

## Architecture

```
Streamlit workbench or CLI
    -> LangGraph supervisor and session checkpoint
    -> Retrieval, diagnosis, ticket action, clarification, or conversation summary
    -> Local MCP stdio tools
        -> Policy retrieval over TF-IDF, FAISS semantic search, or hybrid ranking
        -> Simulated service status
        -> Approved ticket writes and audit history in SQLite
    -> Cited answer or verified workflow result
```

## Why each component exists

| Component | Purpose |
|---|---|
| **LangGraph workflow** | Validates plans, routes tools, checkpoints conversations, and pauses for approval. |
| **Retriever agent** | Checks each answer excerpt against its cited policy chunk. |
| **MCP tools and SQLite** | Read simulated service status and maintain session-scoped tickets with audit history and durable idempotency. |
| **Streamlit workbench** | Provides chat, operations, and evaluation views on the same backend. |

## Quick start (PowerShell)
```powershell
$venvPath = Join-Path $env:TEMP 'agentic-rag-platform-venv'
if (-not (Test-Path (Join-Path $venvPath 'Scripts/python.exe'))) { py -m venv $venvPath }
$python = Join-Path $venvPath 'Scripts\python.exe'
& $python -m pip install -r requirements.txt
& $python -m streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8501
```
Open `http://127.0.0.1:8501` to use the workbench in Mock mode. Run `& $python run_assistant.py` for the CLI. The short path under `%TEMP%` helps avoid Windows path-length failures with model dependencies.

## LLM providers

`LLM_PROVIDER` independently selects the language-model backend and accepts `groq`, `mock`, or `bedrock`. `LOCAL_MODE` continues to control local action tooling; it does not select or override the LLM provider. The default provider is `mock` so the assistant remains runnable without credentials.

- `groq`: uses Groq's chat completions API with `openai/gpt-oss-120b`. Set `GROQ_API_KEY`; optional `LLM_TIMEOUT_SECONDS` defaults to 30. The client makes at most two retries.
- `mock`: deterministic, rule-based local responses; no API credentials required.
- `bedrock`: retains the existing Anthropic Claude on Amazon Bedrock implementation and uses the AWS credential chain. `AWS_REGION` defaults to `ap-south-1`.

The `.env.example` template opts into Groq. Copy it to `.env` and provide your own key to use the real model.

## Phase 2 retrieval architecture

The `data/` folder contains 50 fictional IT policies and runbooks. The original 20 policies are top-level files, and the 30 linked, multi-section Phase 5 documents are under `data/phase5/`. Markdown, UTF-8 text, and text-based PDFs are ingested. Scanned PDFs require OCR. Evaluation labels live outside the indexed corpus under `benchmarks/`.

Set `RETRIEVAL_MODE` to `tfidf`, `semantic`, or `hybrid` (default). The retriever keeps the original TF-IDF baseline and adds:
- **Semantic** search using normalized `all-MiniLM-L6-v2` embeddings in a FAISS inner-product index (cosine-equivalent after normalization).
- **Hybrid** search, the default `RETRIEVAL_MODE`, combining BM25 keyword rankings and semantic rankings using Reciprocal Rank Fusion (RRF).

Documents are chunked by characters (`RAG_CHUNK_SIZE`, default 1000; `RAG_CHUNK_OVERLAP`, default 150). Each chunk retains its portable relative document path, stable corpus-order chunk ID, Markdown section, and PDF page where applicable. A local `.rag_index/` stores the FAISS index and chunk metadata. A corpus/configuration fingerprint detects document additions, edits, deletions, and chunk/model changes; stale indexes are rebuilt. Embeddings are downloaded on first semantic indexing and reused locally afterward.

The RetrieverAgent filters low-scoring chunks before generation and supplies document, chunk, page, and section metadata. It checks each emitted evidence sentence against its cited chunk, attributes an uncited exact excerpt to the chunk that contains it, and omits unsupported sentences. The response includes only the citations used. It abstains when no sentence survives and rejects citation tokens outside the retrieved set. Threshold defaults are TF-IDF `0.05` and semantic/hybrid `0.35`. Runtime overrides use `RAG_MIN_RELEVANCE_SCORE` or a mode-specific `RAG_<MODE>_MIN_RELEVANCE_SCORE`.

## Phase 3 stateful agent workflow

The interactive assistant defaults to `AGENT_ORCHESTRATOR=langgraph`. Its compiled workflow has Supervisor, Knowledge, Diagnostic, Decision, Action, Verification, Clarification, and Conversation Summary nodes. The Supervisor validates the model's plan and tool arguments against a strict allowlist. The Decision node considers diagnostic results, retrieved policy evidence, and missing troubleshooting details. The summary route reads session checkpoints and SQLite records to distinguish created tickets from declined requests. The existing `Orchestrator` remains available through `AGENT_ORCHESTRATOR=baseline`.

Ticket creation, updates, and escalations require explicit user approval. In the CLI, answer `yes` or `no` at each confirmation prompt. Applications can recover a pending request with `workflow.resume_pending(session_id)` and submit a decision with `workflow.run(None, session_id=..., confirmation=True|False)`.

LangGraph checkpoints and bounded conversation history are stored in SQLite at `LANGGRAPH_CHECKPOINT_PATH` (default `.agent_state/checkpoints.sqlite`, Git-ignored). The CLI reuses the session named `default` across launches and displays any pending approval on startup. Set `AGENT_SESSION_ID` to select a separate conversation and ticket namespace. `AGENT_MAX_STEPS` (default 8) and `AGENT_MAX_RETRIES` (default 2) bound work. Invalid plans are retried with sanitized schema feedback. Run traces include node names, tools, outcomes, citations, and latency.

The checkpoint database contains conversation state in local plaintext. Protect it as user data; this demo does not configure encryption, retention, or shared/distributed checkpoint storage.

The `mock` LLM provider uses a safe knowledge-only plan for the new workflow. Use `LLM_PROVIDER=groq` for LLM-based planning and dynamic tool selection. The baseline orchestrator remains available for comparison with its original classifier/routing behavior.

## Phase 6 Streamlit workbench

Run from the repository root using the existing short-path Python environment.

```powershell
$python = Join-Path $env:TEMP 'agentic-rag-platform-venv\Scripts\python.exe'
& $python -m pip install -r requirements.txt
& $python -m streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8501
```

Open `http://127.0.0.1:8501` in your browser. The workbench is a **local single-user demonstration**. Keep it on loopback and avoid publishing or proxying it. It has no sign-in or role management. The web workspace picker selects only workspaces created by the application, and ticket reads and exports are restricted to that selected workspace. The CLI's default session is a separate namespace. SQLite files contain local plaintext records.

- **AI Copilot** saves conversations to LangGraph checkpoints. Select a workspace in the sidebar and set the model and retrieval mode under **Model and retrieval settings**. Completed answers show supporting excerpts and execution traces. Pending approvals survive refresh and restart. Select **Approve** or **Reject** on the saved request. Finish the request before changing its configuration.
- **Operations Intelligence** shows counts, distributions, and trends calculated from saved tickets for the active workspace. Request ticket creation, updates, or escalation through the approval queue. Filter the register before downloading a CSV. **Check service health** invokes the simulated status tools through local MCP.
- **AI Evaluation Analytics** loads the Phase 5 JSON and CSV artifacts. Select development or holdout, then choose mock or live Groq. Switch between raw and gated retrieval, inspect failed cases, and download the report. Historical metrics came from 60 questions and chunk-ranked results. Phase 5 uses a larger, document-ranked benchmark. Scripted workflow checks, native model planning, protocol probes, and unmeasured human review appear with separate labels.

The default web provider is Mock. Its chat planner handles knowledge questions. The structured ticket forms exercise the real approval workflow in either provider mode. To enable Groq, set `GROQ_API_KEY` in the server environment or a local ignored `.env`, then select **Groq** in the app. Workspace preferences are saved in `WEB_WORKSPACE_DB` (default `.agent_state/web-workspaces.sqlite`). The workflow and tickets use `LANGGRAPH_CHECKPOINT_PATH` and `TICKET_DB_PATH`. `WEB_REPORTS_DIR` accepts a local report directory. Existing web workspaces keep their saved preferences when defaults change.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

TF-IDF runs with lexical search and has the lowest measured latency. Semantic and hybrid use cached embedding weights. On the offline Phase 5 holdout, gated Recall@5 was **98.33% semantic**, **95.00% hybrid**, and **93.33% TF-IDF**. Those figures describe the fictional corpus and evaluation setup. The app keeps all three choices and the existing evaluation thresholds.

## Phase 4 MCP tools and persistent tickets

The local LangGraph workflow defaults to `AGENT_TOOL_TRANSPORT=mcp`. For each tool call, the client starts the bundled server with the same Python interpreter, initializes an official MCP SDK session over stdio, discovers the tool schema, and invokes the tool. The SDK closes and reaps the child process when the call finishes or times out. Set `MCP_TIMEOUT_SECONDS` to change the default 90-second request deadline. Set `AGENT_TOOL_TRANSPORT=direct` to run the same LangGraph tool adapters in-process.

| MCP tool | Behavior |
| --- | --- |
| `create_ticket` | Open a ticket with a category, description, and priority after approval |
| `ticket_status` | Read a ticket, its resolution details, and its audit history |
| `list_tickets` | List session tickets with optional status filtering and pagination |
| `update_ticket` | Change the requested ticket fields after approval |
| `escalate_ticket` | Raise an active ticket to High priority and record the reason after approval |
| `ticket_analytics` | Count session tickets by status, priority, and category |
| `system_health` | Look up simulated service health |
| `knowledge_retrieval` | Query the configured RAG pipeline |

Ticket data and audit history live in `TICKET_DB_PATH` (default `.agent_state/tickets.sqlite`, Git-ignored). Keep the same session ID and database path to access tickets after a restart. Ticket writes commit together with their audit event and durable idempotency record. If an approved operation is replayed, it returns its original result. A new approved request is a separate operation.

The stdio server uses the local OS trust boundary. The host binds the session ID and approval for the exact tool arguments at launch. Standalone clients can discover the schemas and invoke read-only tools with `src/mcp_servers/support_mcp_server.py`. Both SQLite files contain plaintext user data. The AWS Lambda configuration uses the legacy deployment path.

## Index, evaluate, and test (PowerShell)

Build or reuse the default hybrid FAISS index:
```powershell
& $python src\rag\index_documents.py --mode hybrid
```

Run the automated tests:
```powershell
& $python -m pytest -q
```

Unit tests inject deterministic mock embeddings and do not download model weights. Semantic indexing and the benchmark require `sentence-transformers`, PyTorch, FAISS, and access to the model weights on first use. A local CPU benchmark is not a production-scale performance claim; tune thresholds on representative organization-specific validation data before deployment.

## Phase 5 evaluation

The versioned manifests in `benchmarks/phase5/` contain 174 authored cases, split into 87 development and 87 holdout cases. Each split contains 60 in-domain questions, 10 out-of-domain questions, and 17 workflow or security scenarios. The retrieval labels in the two splits refer to disjoint groups of expanded documents. Both indexes contain the full corpus, as they would in the application. The runner freezes the existing default thresholds and chunk settings for both splits.

Run the offline evaluation with the cached embedding model in the existing short-path environment.

```powershell
$python = Join-Path $env:TEMP 'agentic-rag-platform-venv\Scripts\python.exe'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
& $python -B src\evaluation\run_phase5.py --split development --provider mock
& $python -B src\evaluation\run_phase5.py --split holdout --provider mock
& $python -B -m pytest -q
```

For an optional live run, configure `GROQ_API_KEY` in the environment or local `.env` first. Start with development. The same command accepts `--split holdout` for a final live measurement. Provider-specific filenames keep live results separate.

```powershell
& $python -B src\evaluation\run_phase5.py --split development --provider groq
```

### Metric definitions

| Evaluation | Method |
| --- | --- |
| Retrieval | Each mode ranks a fixed 50-chunk candidate pool. The first hit per document determines its rank. Gated retrieval first drops chunks below the mode threshold. Recall@k is the fraction of labeled documents found in the first k ranks. Precision@5 is the number of unique relevant documents divided by five. MRR@5 is reciprocal rank of the first relevant document, or zero beyond rank five. Reported rejection rates use separate in-domain and out-of-domain denominators. |
| Answer | The runtime uses up to three chunks. Correctness is a deterministic proxy for at least one matched expected fact and full support for the emitted claims. Completeness is the fraction of expected evidence sentences present. Citation validity checks token provenance. Citation support independently checks emitted sentences against the cited evidence. The report counts unsupported sentences emitted and discarded separately. Abstentions have no citation denominator. |
| Agent | Provider cohorts measure actual planner routing and independent intent classification. Scripted plans measure execution and validation with controlled inputs. Checks inspect tool arguments, conditional routing, clarification questions, completed steps, checkpoints, and SQLite outcomes. |
| Security | Tests cover hostile user and document text, malformed plans, unsupported tools, scoped ticket reads, rejected approvals, replay, and duplicate actions. Direct stdio probes invoke create, update, and escalate without a host grant and compare the ticket and audit tables before and after. |
| Performance | Reports include wall-clock retrieval, answer, workflow, and MCP timings. Workflow time sums actual run and resume calls. Knowledge calls in the workflow evaluation use the in-process hybrid agent to avoid loading the embedding model for each case. Ticket and health calls use stdio MCP. p95 uses nearest rank with at least 20 samples. Retry counts cover graph planning and decision attempts. Token counts use provider telemetry where available. |

### Reports and limitations

`reports/phase5/` contains one JSON report, a case-level CSV, and an aggregate CSV per split and provider. JSON includes failed case IDs and checks, data hashes, metric denominators, timings, model configuration, and methodology. All answer and clarification scores are automated proxies. Human review and LLM-as-judge fields are empty. The conservative extractive check can discard valid paraphrases, and exact evidence matching does not establish semantic entailment or evidence relevance. Authored security scenarios cover specific local boundaries.

### Offline results

The run indexed 152 chunks from 50 documents. The holdout document-level results use 60 in-domain and 10 out-of-domain questions.

| Mode | Variant | Recall@1 | Recall@3 | Recall@5 | Precision@5 | MRR@5 | OOD rejected |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| TF-IDF | Raw | 72.50% | 90.00% | 93.33% | 23.67% | 0.881 | 7/10 |
| TF-IDF | Gated | 72.50% | 90.00% | 93.33% | 23.67% | 0.881 | 7/10 |
| Semantic | Raw | 74.17% | 95.83% | 98.33% | 24.67% | 0.915 | 0/10 |
| Semantic | Gated | 74.17% | 95.83% | 98.33% | 24.67% | 0.915 | 10/10 |
| Hybrid | Raw | 65.83% | 90.00% | 95.00% | 24.00% | 0.843 | 0/10 |
| Hybrid | Gated | 65.83% | 90.00% | 95.00% | 24.00% | 0.843 | 10/10 |

Development gated Recall@5 was 91.67% for TF-IDF, 98.33% for semantic retrieval, and 91.67% for hybrid. The mock answer run passed every answer check on 44/70 development cases and 51/70 holdout cases. On holdout, the correctness proxy passed 53/70 and in-domain fact coverage averaged 70.00%. All 52 holdout answers with claims passed the citation validity and extractive-support checks.

Both splits passed 8/8 scripted agent cases, 7/7 scripted security cases, and the raw MCP mutation probe. The mock planner passed 1/8 agent cases per split, primarily because its baseline plans route to knowledge retrieval. Direct MCP create, update, and escalate attempts without a host grant left ticket and audit state intact. Each report lists the failed cases by suite and cohort. Live Groq, human review, and LLM-as-judge scores were unavailable for these evaluation runs.

The original 60-question dataset is `benchmarks/retrieval_questions.json`. Its historical reports remain at `reports/retrieval_benchmark.json` and `reports/retrieval_benchmark.csv` with **97.17% hybrid Recall@5** and **90.72% Recall@3**. Its chunk-ranked metrics and 20-document corpus differ from the Phase 5 method. To replay it separately, copy only the top-level Markdown files from `data/` into an isolated directory and pass that directory to `src/rag/evaluate_retrieval.py --data-dir`, with a separate `--index-dir` and `--output-dir`.

## Legacy AWS reference

The AWS SAM template and Lambda handlers in this repository describe the earlier path with S3, DynamoDB, and API Gateway. The template expects a separately provisioned Bedrock Knowledge Base. The legacy AWS path predates the local LangGraph, stdio MCP, and Streamlit workbench and remains unverified for deployment.


## Folder structure

| Path | Contents |
| --- | --- |
| streamlit_app.py, run_assistant.py | Workbench and CLI entry points |
| data/ | 50 fictional policies and runbooks |
| benchmarks/, reports/ | Datasets, offline evaluation results, and screenshots |
| src/agents/, src/mcp_servers/ | LangGraph orchestration, grounding, LLM providers, MCP, and tickets |
| src/application/ | Workbench service layer and Streamlit pages |
| src/evaluation/, src/rag/ | Evaluation, retrieval, and indexing |
| tests/ | Unit and integration tests |
| infra/ | Legacy AWS SAM reference |

## Verification

The current local suite has 78 tests, including Streamlit interaction, approval recovery, workspace isolation, and duplicate-action checks. Browser captures with fictional records are included for [Copilot](reports/phase6/screenshots/ai-copilot.png), [Operations](reports/phase6/screenshots/operations-intelligence.png), and [Evaluation](reports/phase6/screenshots/ai-evaluation-analytics.png). The workbench is intended for a trusted local user.
