"""FastAPI transport for the isolated public demo."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import hmac
from ipaddress import ip_address
import logging
import sqlite3
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from starlette.datastructures import MutableHeaders

from src.application.demo_sessions import DemoSessions, DemoSettings, QuotaExceeded, SESSION_SECONDS
from src.application.reports import ReportRepository, ReportUnavailable
from src.application.service import TICKET_FIELDS, WorkspaceError
from llm_client import ProviderTimeoutError
from mcp_tool_client import MCPTimeoutError
from workflow_tools import ToolValidationError

LOG = logging.getLogger(__name__)
MAX_BODY = 16_384
Mode = Literal["tfidf", "semantic", "hybrid"]
Split = Literal["development", "holdout"]
Provider = Literal["mock", "groq"]
Status = Literal["Open", "In Progress", "Escalated", "Resolved", "Closed"]
Priority = Literal["Low", "Medium", "High"]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
Category = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")]
TicketId = Annotated[str, StringConstraints(pattern=r"^TCK-[A-F0-9]{8,32}$")]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Chat(Input):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    retrieval_mode: Mode


class Decision(Input):
    approved: bool


class CreateTicket(Input):
    issue_type: Category
    description: Text
    priority: Priority


class UpdateTicket(Input):
    ticket_id: TicketId
    issue_type: Category | None = None
    description: Text | None = None
    priority: Priority | None = None
    status: Status | None = None
    resolution_details: Annotated[str, StringConstraints(max_length=1000)] | None = None


class EscalateTicket(Input):
    ticket_id: TicketId
    reason: Text


def fail(status, code, message, headers=None):
    return HTTPException(status, {"code": code, "message": message}, headers=headers)


def error(status, code, message, headers=None):
    return JSONResponse({"code": code, "message": message}, status, headers=headers)


class RequestLimits:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def safe_send(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["cache-control"] = "no-store"
                headers["x-content-type-options"] = "nosniff"
            await send(message)

        if scope["method"] != "POST":
            await self.app(scope, receive, safe_send)
            return
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > MAX_BODY:
                await error(413, "body_too_large", "The request exceeds the allowed size.")(scope, receive, safe_send)
                return
            if not message.get("more_body"):
                break

        sent = False

        async def replay():
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self.app(scope, replay, safe_send)


def gateway(request: Request):
    sessions = request.app.state.sessions
    secret = request.headers.get("x-demo-proxy-key", "").encode()
    if not hmac.compare_digest(secret, sessions.key):
        raise fail(401, "unauthorized", "Demo gateway credentials are required.")
    # Only the authenticated gateway supplies this header. Local Next.js uses loopback.
    try:
        return str(ip_address(request.headers.get("x-demo-client-ip", "127.0.0.1")))
    except ValueError:
        raise fail(400, "invalid_client", "The client address is invalid.") from None


def visitor(request: Request, client: Annotated[str, Depends(gateway)]):
    sessions = request.app.state.sessions
    sessions.throttle(client, "read")
    method, _, token = request.headers.get("authorization", "").partition(" ")
    workspace = sessions.lookup(token) if method.lower() == "bearer" else None
    if not workspace:
        raise fail(401, "session_required", "Start a new demo session to continue.")
    return workspace


Gateway = Annotated[str, Depends(gateway)]
Visitor = Annotated[str, Depends(visitor)]
router = APIRouter(prefix="/v1")


def service(request):
    return request.app.state.sessions.service


def session_info(request, workspace):
    prefs = service(request).workspace(workspace)
    return {"provider": prefs["provider"], "retrieval_mode": prefs["retrieval_mode"]}


async def run_work(request, client, workspace, function):
    state = request.app.state
    if state.active and not state.active.done():
        raise fail(503, "demo_busy", "The demo is processing a request. Try again shortly.", {"Retry-After": "3"})
    state.sessions.throttle(client, "work" if workspace else "create", workspace)
    job = asyncio.get_running_loop().run_in_executor(state.executor, function)
    state.active = job
    # The response deadline must not unlock the SQLite mutation while it is still running.
    job.add_done_callback(lambda result: result.exception() if not result.cancelled() else None)
    try:
        return await asyncio.wait_for(asyncio.shield(job), state.settings.timeout_seconds)
    except (TimeoutError, ProviderTimeoutError, MCPTimeoutError):
        raise fail(504, "request_timeout", "The request timed out. Refresh saved activity before retrying.") from None


def require_idle(app, workspace):
    history = app.chat(workspace, history_limit=1)
    if history["pending"] or history["interrupted"]:
        raise fail(409, "workflow_pending", "Resolve the saved workflow before starting another request.")


@router.post("/sessions", status_code=201)
async def create_session(request: Request, client: Gateway):
    sessions = request.app.state.sessions
    auth = request.headers.get("authorization", "").removeprefix("Bearer ")
    if workspace := sessions.lookup(auth):
        return session_info(request, workspace)
    token, workspace = await run_work(request, client, None, sessions.create)
    return {**session_info(request, workspace), "token": token, "expires_in": SESSION_SECONDS}


@router.get("/session")
def get_session(request: Request, workspace: Visitor):
    return session_info(request, workspace)


@router.get("/conversation")
def conversation(request: Request, workspace: Visitor):
    return service(request).chat(workspace)


@router.post("/chat")
async def chat(request: Request, body: Chat, workspace: Visitor, client: Gateway):
    app = service(request)

    def submit():
        require_idle(app, workspace)
        info = session_info(request, workspace)
        if info["retrieval_mode"] != body.retrieval_mode:
            app.configure(workspace, info["provider"], body.retrieval_mode)
        app.send(workspace, body.query)
        return app.chat(workspace)

    return await run_work(request, client, workspace, submit)


@router.get("/approvals/pending")
def pending(request: Request, workspace: Visitor):
    history = service(request).chat(workspace, history_limit=1)
    return {key: history[key] for key in ("pending", "interrupted")}


@router.post("/conversation/recover")
async def recover(request: Request, workspace: Visitor, client: Gateway):
    app = service(request)

    def resume():
        app.recover(workspace)
        return app.chat(workspace)

    return await run_work(request, client, workspace, resume)


@router.post("/approvals/{action_id}")
async def decide(request: Request, body: Decision, workspace: Visitor, client: Gateway,
                 action_id: Annotated[str, Path(pattern=r"^[a-f0-9]{64}$")]):
    app = service(request)

    def apply():
        app.decide(workspace, action_id, body.approved)
        return app.chat(workspace)

    return await run_work(request, client, workspace, apply)


def ticket_fields(record):
    return {key: record[key] for key in TICKET_FIELDS} if record else None


@router.get("/tickets")
def tickets(request: Request, workspace: Visitor,
            search: Annotated[str, Query(max_length=100)] = "", status: Status | None = None,
            priority: Priority | None = None, offset: Annotated[int, Query(ge=0, le=100000)] = 0):
    summary = service(request).operations(workspace)
    records = summary.pop("records")
    term = search.strip().casefold()
    selected = [row for row in records if (not status or row["status"] == status)
                and (not priority or row["priority"] == priority)
                and term in " ".join(row[key] for key in ("ticket_id", "description", "issue_type")).casefold()]
    return {**summary, "total": len(records), "matched": len(selected),
            "records": [ticket_fields(row) for row in selected[offset:offset + 25]]}


@router.get("/tickets/{ticket_id}")
def ticket(request: Request, ticket_id: TicketId, workspace: Visitor):
    record = service(request).ticket(workspace, ticket_id)
    if "error" in record:
        raise fail(404, "ticket_missing", "Ticket not found in this demo session.")
    audit = []
    for event in record["audit_history"]:
        details = event["details"]
        audit.append({**event, "details": {
            "before": ticket_fields(details["before"]), "after": ticket_fields(details["after"]),
            "reason": details.get("reason"),
        }})
    return {**ticket_fields(record), "audit_history": audit}


@router.post("/ticket-operations/{operation}", status_code=202)
async def ticket_operation(request: Request, operation: Literal["create", "update", "escalate"],
                           body: dict, workspace: Visitor, client: Gateway):
    schema = {"create": CreateTicket, "update": UpdateTicket, "escalate": EscalateTicket}[operation]
    values = schema.model_validate(body).model_dump(exclude_none=True)
    app = service(request)

    def queue():
        require_idle(app, workspace)
        if "ticket_id" in values and "error" in app.ticket(workspace, values["ticket_id"]):
            raise fail(404, "ticket_missing", "Ticket not found in this demo session.")
        app.request_ticket_action(workspace, f"{operation}_ticket", values)
        return app.chat(workspace)

    return await run_work(request, client, workspace, queue)


@router.get("/service-health")
async def service_health(request: Request, workspace: Visitor, client: Gateway):
    results = await run_work(request, client, workspace, lambda: service(request).service_health(workspace))
    return {"simulated": True, "services": results}


@router.get("/evaluations/historical")
def historical(request: Request, client: Gateway):
    request.app.state.sessions.throttle(client, "read")
    count, summaries = request.app.state.reports.historical()
    return {"question_count": count, "summaries": summaries}


@router.get("/evaluations/historical/{format}")
def historical_download(format: Literal["json", "csv"], request: Request, client: Gateway):
    request.app.state.sessions.throttle(client, "read")
    name, data = request.app.state.reports.historical_download(format)
    return Response(data, media_type="application/json" if format == "json" else "text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/evaluations/{split}/{provider}")
def evaluation(split: Split, provider: Provider, request: Request, client: Gateway):
    request.app.state.sessions.throttle(client, "read")
    report = request.app.state.reports.load(split, provider)
    return {**{key: value for key, value in report.data.items() if key != "results"}, "cases": report.cases}


@router.get("/evaluations/{split}/{provider}/{format}")
def evaluation_download(split: Split, provider: Provider, format: Literal["json", "csv", "aggregate"],
                        request: Request, client: Gateway):
    request.app.state.sessions.throttle(client, "read")
    report = request.app.state.reports.load(split, provider)
    suffix = {"json": ".json", "csv": ".csv", "aggregate": "-aggregate.csv"}[format]
    name = f"{split}-{provider}{suffix}"
    return Response(report.downloads[name], media_type="application/json" if format == "json" else "text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


def create_app(settings=None):
    @asynccontextmanager
    async def lifespan(app):
        app.state.settings = settings or DemoSettings.from_env()
        app.state.sessions = DemoSessions(app.state.settings)
        app.state.reports = ReportRepository()
        app.state.active = None
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="demo-workflow") as executor:
            app.state.executor = executor
            yield

    app = FastAPI(title="Enterprise Copilot demo", lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)
    app.add_middleware(RequestLimits)
    app.include_router(router)

    @app.get("/health/live")
    def live():
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready(request: Request):
        try:
            request.app.state.sessions.healthy()
            request.app.state.reports.load("holdout", "mock")
        except (sqlite3.Error, ReportUnavailable):
            raise fail(503, "not_ready", "The backend is still unavailable.") from None
        return {"status": "ready"}

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return JSONResponse(exc.detail, exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    @app.exception_handler(ValidationError)
    async def invalid(request, exc):
        return error(422, "invalid_request", "Check the request fields and length limits.")

    @app.exception_handler(QuotaExceeded)
    async def limited(request, exc):
        return error(429, "rate_limited", "The demo request limit was reached. Try again later.",
                     {"Retry-After": str(exc.retry_after)})

    @app.exception_handler(ReportUnavailable)
    async def missing_report(request, exc):
        return error(404, "report_unavailable", "The selected evaluation report is unavailable.")

    @app.exception_handler(ToolValidationError)
    async def invalid_operation(request, exc):
        return error(422, "invalid_operation", str(exc))

    @app.exception_handler(WorkspaceError)
    async def changed(request, exc):
        return error(409, "workspace_changed", "The saved workflow changed. Refresh its status and try again.")

    @app.exception_handler(Exception)
    async def unexpected(request, exc):
        LOG.error("Demo request failed (%s).", type(exc).__name__)
        return error(500, "server_error", "The demo could not finish the request.", {"Cache-Control": "no-store"})

    return app


app = create_app()
