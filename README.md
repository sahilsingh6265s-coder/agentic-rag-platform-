# Agentic RAG Platform with MCP on AWS

An IT Support Assistant that combines **RAG**, a **multi-agent system**, and **MCP-style tool calling**, deployable as **serverless AWS infrastructure**.

## The problem it solves
Traditional chatbots either (a) hallucinate answers because they're not grounded in real company data, or (b) can only talk, not act. This platform fixes both: it retrieves answers from real documents (RAG) and can take real actions like creating support tickets (via MCP tools) — routed intelligently by a multi-agent orchestrator.

## Architecture

```
User Query
    |
    v
[Orchestrator Agent] --classifies intent-->
    |                                   |
    v                                   v
KNOWLEDGE path                     ACTION path
    |                                   |
    v                                   v
[Retriever Agent]                [Action Agent]
    |                                   |
    v                                   v
RAG (Bedrock Knowledge Base   MCP Tools (Lambda):
 -> OpenSearch Serverless)     - create_ticket
    |                          - check_system_status
    v                                   |
    +----------> [Summarizer] <---------+
                       |
                       v
                Final response to user
```

## Why each component exists

| Component | Purpose |
|---|---|
| **Orchestrator Agent** | Single decision point — routes each query to the right specialist. This is the "multi-agent" core. |
| **Retriever Agent + RAG** | Grounds answers in real documents instead of letting the LLM guess/hallucinate. |
| **Action Agent + MCP Tools** | Lets the system actually DO things (create tickets, check live system status), not just answer questions. This is what makes it "agentic" rather than just conversational. |
| **AWS Serverless Layer** | Makes the whole thing scalable and cost-efficient — you pay per request, not for idle servers. |

## How to actually use it (no coding required)
```bash
pip install -r requirements.txt
python3 run_assistant.py
```
This opens an interactive prompt — just type a question in plain English (e.g. "how often do I reset my password?") and press Enter. The assistant answers or takes action (like creating a ticket) automatically. Type `exit` to quit. This is the actual "product" — everything else in this repo is the engine underneath it.

## Local development (for exploring/modifying the code)
```bash
pip install -r requirements.txt
cd src/agents
python3 orchestrator.py   # runs 4 pre-set test queries through the full pipeline
```
Local mode uses:
- TF-IDF retrieval (swap for Bedrock Knowledge Bases in prod — see `src/rag/retriever.py`)
- A rule-based mock LLM for classification (swap for Claude on Bedrock — see `src/agents/llm_client.py`)
- In-memory ticket/status stores (swap for DynamoDB in prod)

This "local-first, cloud-swappable" design means the logic is provably correct before any cloud spend, and the interface never changes when you flip to production.

## Production deployment (AWS)
```bash
cd infra
sam build
sam deploy --guided
```
This provisions:
- **S3** — stores source documents that feed the knowledge base
- **Bedrock Knowledge Base** (provisioned separately, backed by **OpenSearch Serverless**) — managed RAG
- **Lambda** — Orchestrator, Ticket tool, Status tool (all serverless, scale to zero)
- **DynamoDB** — tickets table, conversation state table
- **API Gateway** — exposes `/query` endpoint
- **IAM** — least-privilege roles per function

## What to say in an interview (2-minute version)
"I built a multi-agent IT support assistant. An orchestrator classifies each query as a knowledge question or an action request. Knowledge questions go through a RAG pipeline grounded in real company docs, so answers are accurate instead of hallucinated. Action requests go through MCP-style tools — the agent can check live system status or create a support ticket, so it actually resolves things instead of just describing them. I designed it local-first with a swappable backend, so the exact same interface runs on my laptop with zero cost, or on AWS with Bedrock, Lambda, and DynamoDB for a real scalable deployment."

## Folder structure
```
agentic-rag-platform/
├── data/                  # sample knowledge base documents
├── src/
│   ├── rag/               # retriever.py - RAG engine (local + Bedrock)
│   ├── agents/             # orchestrator, retriever agent, action agent, llm_client
│   └── mcp_servers/        # ticket tool, status tool (MCP-style callable tools)
├── infra/
│   └── template.yaml       # AWS SAM infrastructure-as-code
└── tests/
```

## Honest status
This project runs and is fully testable **locally** (verified end-to-end). The AWS layer (`infra/template.yaml`) is written and its Lambda handlers exist (`orchestrator_lambda.py`, and `lambda_handler` functions in both MCP tool servers), but it has **not been deployed live** — that would be the next real step, not just a paper design.

## Possible extensions (good "future work" talking points)
- Add a **Summarizer Agent** LLM pass that rewrites the final answer in a friendlier tone
- Add a feedback loop: when a ticket is resolved, feed the resolution back into the knowledge base
- Add a real MCP client/server handshake using the official MCP SDK instead of direct Python function calls (current version simulates the MCP *pattern*, not the wire protocol)
- Add CloudWatch dashboards for agent latency and tool-call success rate
- Add automated tests in `tests/`
