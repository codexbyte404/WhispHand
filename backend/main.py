"""FastAPI app (plan 7.3, 7.4, 7.12 X7 X8 X23). MVP: demo mode only.

`create_app()` builds everything; `backend.main:app` is resolved lazily (module __getattr__) so that importing this
module has no side effects, while `uvicorn backend.main:app` still works without --factory.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import pathlib
import time
from typing import Any

from fastapi import FastAPI, Request, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from backend.config import Settings, StartupAbort, enforce_startup, get_settings
from backend.core import event_bus as eb
from backend.core.input_router import InputRejected, InputRouter
from backend.core.types import ModuleStatus
from backend.core.ws_hub import WsHub, envelope
from backend.demo.adapter import Mailbox
from backend.demo.limits import DemoLimiter
from backend.demo.store import DemoStore
from backend.llm.gemini_client import GeminiClient, Transport
from backend.mcp_server.server import McpServer
from backend.mcp_server.simulated import SimulatedDeps, build_simulated_handlers
from backend.orchestrator.task_manager import TaskManager
from backend.security.audit import strip_grant_keys
from backend.security.confirmation import ConfirmationRegistry
from backend.security.estop import EmergencyStop
from backend.security.permissions import SafetyGate
from backend.security.privacy import DEMO_SETTABLE, ConsentStore, EgressGuard
from backend.security.session import AccessDenied, LimitedError, Session, SessionManager, client_ip

ROOT = pathlib.Path(__file__).resolve().parent.parent
COOKIE = "wh_session"
CSRF_HEADER = "x-whisphand-csrf"
VERSION = "0.1.0"
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
    "font-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict | None = None, headers: dict | None = None) -> None:
        self.status, self.code, self.message, self.details, self.headers = status, code, message, details, headers or {}


def _err(e: ApiError) -> JSONResponse:
    body: dict[str, Any] = {"error": {"code": e.code, "message": e.message}}
    if e.details:
        body["error"]["details"] = e.details
    return JSONResponse(body, status_code=e.status, headers=e.headers)


class _Owners:
    """Lets the registry (built first) use the TaskManager (built after it) as TaskOwners."""

    target: TaskManager | None = None

    def register(self, task_id, session_id):
        self.target.register(task_id, session_id)  # type: ignore[union-attr]

    def owner_of(self, task_id):
        return self.target.owner_of(task_id) if self.target else None

    def forget(self, task_id):
        self.target.forget(task_id)  # type: ignore[union-attr]


class ConsentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    flag: str
    value: bool


class ConfirmBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation_id: str
    correlation_id: str
    step_index: int
    approved: bool


def create_app(settings: Settings | None = None, transport: Transport | None = None) -> FastAPI:
    s = settings or get_settings()
    enforce_startup(s)
    if not s.is_demo:
        from backend.app_local import create_local_app

        return create_local_app(s, transport)

    bus = eb.EventBus()
    consent = ConsentStore()
    egress = EgressGuard(consent)
    limiter = DemoLimiter(s)
    store = DemoStore(s)
    mailbox = Mailbox()
    owners = _Owners()
    registry = ConfirmationRegistry(s, bus, owners)
    estop = EmergencyStop(bus, registry.cancel_all)
    gate = SafetyGate(registry, estop)
    gemini = GeminiClient(s, egress, spend=limiter, transport=transport)

    def mcp_factory(tm: TaskManager) -> McpServer:
        handlers = build_simulated_handlers(SimulatedDeps(store, mailbox, registry, tm, s.search_url_template))
        return McpServer(gate, handlers, tm.token_for)

    tm = TaskManager(s, bus, mcp_factory, gate, registry, gemini, consent, on_terminal=limiter.release_slot)
    owners.target = tm
    sessions = SessionManager(s, limiter)
    router = InputRouter(s, bus, estop, mailbox)

    def status_body(session_id: str | None) -> dict[str, Any]:
        off = ModuleStatus(state="off", detail="demo").model_dump()
        ready = ModuleStatus(state="ready").model_dump()
        return {
            "version": VERSION, "mode": "demo",
            "modules": {"gesture": off, "voice": off, "execution": off, "fusion": ready, "orchestrator": ready, "security": ready, "llm": ready},
            "settings": {"camera_enabled": False, "mic_enabled": False, "gesture_control_armed": False, "wake_word_enabled": False, "speech_mode": "local_only"},
            "consent": consent.state(session_id).model_dump(),
            "estop": {"engaged": estop.engaged, "since": estop.since, "source": estop.source},
            "browser": {"state": "not_initialized", "detail": "demo", "since": time.time(), "restart_count": 0},
            "speech_mode": "local_only",
        }

    hub = WsHub(s, bus, status_body, registry.pending_for_session)
    for hook in (store.purge, consent.purge, limiter.forget_session, registry.purge_session, tm.purge_session, hub.purge):
        sessions.register_purge_hook(hook)

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI):
        async def sweeper() -> None:
            while True:
                await asyncio.sleep(60)
                sessions.sweep()

        job = asyncio.create_task(sweeper())
        yield
        job.cancel()

    app = FastAPI(title="WhispHand demo", version=VERSION, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.parts = dict(settings=s, bus=bus, consent=consent, limiter=limiter, store=store, registry=registry, estop=estop,
                           gate=gate, tm=tm, sessions=sessions, router=router, hub=hub, mailbox=mailbox, gemini=gemini)

    # -- middleware -----------------------------------------------------------------------------
    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        if path not in ("/healthz", "/health") and not sessions.host_allowed(request.headers.get("host")):
            resp: Response = _err(ApiError(403, "forbidden", "Request blocked"))
        elif request.method not in ("GET", "HEAD", "OPTIONS") and path.startswith("/api/") and not sessions.origin_allowed(request.headers.get("origin")):
            resp = _err(ApiError(403, "forbidden", "Request blocked"))
        else:
            resp = await call_next(request)
        resp.headers["Content-Security-Policy"] = CSP
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, e: ApiError):
        return _err(e)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, e: RequestValidationError):
        return _err(ApiError(422, "invalid_request", "The request was not accepted"))  # never echo input

    def session_of(request: Request, csrf: bool = True) -> Session:
        sess = sessions.get(request.cookies.get(COOKIE))
        if sess is None:
            raise ApiError(401, "unauthenticated", "Session required")
        if csrf and request.method not in ("GET", "HEAD") and not sessions.csrf_ok(sess, request.headers.get(CSRF_HEADER)):
            raise ApiError(403, "forbidden", "Request blocked")
        return sess

    def ip_of(request: Request) -> str:
        peer = request.client.host if request.client else None
        return client_ip(request.headers.get("x-forwarded-for"), peer, s.trusted_proxy_hops)

    def limited(lim) -> ApiError:
        h = {"Retry-After": str(lim.retry_after_s)} if lim.retry_after_s else {}
        msg = "Too many requests" if lim.status == 429 else "The demo is unavailable for now"
        return ApiError(lim.status, lim.code, msg, headers=h)

    # -- routes ---------------------------------------------------------------------------------
    @app.get("/healthz")
    @app.get("/health")  # Cloud Run's front end reserves some paths ending in "z"; /health always reaches the app
    async def healthz():
        return {"status": "ok", "mode": "demo", "version": VERSION}

    @app.get("/api/demo/inbox")
    async def demo_inbox(request: Request):
        """The synthetic mock mailbox (headers only), so the judge page can show what can be pointed at."""
        session_of(request)
        return {"notice": mailbox.notice,
                "emails": [{"id": e.id, "subject": e.subject, "from_name": e.from_name} for e in mailbox.emails]}

    @app.post("/api/session")
    async def create_session(request: Request):
        try:
            body = await request.json() if await request.body() else {}
        except ValueError:
            raise ApiError(422, "invalid_request", "The request was not accepted") from None
        code = body.get("access_code") if isinstance(body, dict) else None
        try:
            sess = sessions.issue_demo_session(request.headers.get("origin"), ip_of(request), code if isinstance(code, str) else None)
        except LimitedError as e:
            raise limited(e.limited) from None
        except AccessDenied:
            raise ApiError(403, "forbidden", "Request blocked") from None
        store.open_session(sess.id)
        max_age = s.demo_session_max_min * 60
        resp = JSONResponse({"csrf_token": sess.csrf, "role": sess.role, "expires_at": sess.created + max_age})
        resp.set_cookie(COOKIE, sess.id, max_age=max_age, httponly=True, secure=True, samesite="strict", path="/")
        return resp

    @app.delete("/api/session")
    async def end_session(request: Request):
        sess = session_of(request)
        sessions.end(sess.id)
        resp = Response(status_code=204)
        resp.delete_cookie(COOKIE, path="/")
        return resp

    @app.get("/api/status")
    async def status(request: Request):
        return status_body(session_of(request).id)

    @app.get("/api/settings")
    async def get_settings_route(request: Request):
        session_of(request)
        return status_body(None)["settings"]

    @app.get("/api/browser/status")
    async def browser_status(request: Request):
        session_of(request)
        return status_body(None)["browser"]

    for path in ("/api/estop", "/api/estop/reset", "/api/settings", "/api/browser/setup"):
        @app.post(path)
        async def _forbidden(request: Request):
            session_of(request)
            raise ApiError(403, "forbidden", "Not allowed for this session")

    @app.post("/api/settings/consent")
    async def set_consent(request: Request, body: ConsentBody):
        sess = session_of(request)
        if body.flag not in DEMO_SETTABLE:
            raise ApiError(403, "forbidden", "Not allowed for this session")
        state = consent.set(body.flag, body.value, sess.id)
        await bus.publish(eb.EVT_SETTINGS_CHANGED, {"key": f"consent.{body.flag}", "value": body.value, "session_id": sess.id})
        return state.model_dump()

    @app.post("/api/task", status_code=202)
    async def post_task(request: Request):
        sess = session_of(request)
        lim = limiter.check_task(sess.id, ip_of(request))  # plan X2: after auth, before validation
        if lim is not None:
            raise limited(lim)
        try:
            try:
                body = await request.json()
            except ValueError:
                raise ApiError(422, "invalid_request", "The request was not accepted") from None
            text = body.get("text") if isinstance(body, dict) else None
            sel = body.get("selected_email_id") if isinstance(body, dict) else None
            if not isinstance(text, str) or (sel is not None and not isinstance(sel, str)) or set(body) - {"text", "selected_email_id"}:
                raise ApiError(422, "invalid_request", "The request was not accepted")
            if tm.is_busy(sess.id):
                raise ApiError(409, "conflict", "A task is already running", {"reason": "busy"})
            try:
                res = await router.submit_typed(text, sess.id, sel)
            except InputRejected as r:
                status_code, code = (423, "estop_engaged") if r.reason == "estop_engaged" else (422, "invalid_request")
                raise ApiError(status_code, code, "The request was not accepted") from None
            return {"correlation_id": res.correlation_id, "utterance_id": res.utterance_id}
        except ApiError:
            limiter.release_slot()
            raise

    @app.post("/api/task/confirm")
    async def confirm(request: Request, body: ConfirmBody):
        sess = session_of(request)
        r = await registry.resolve(body.confirmation_id, body.correlation_id, body.step_index, body.approved, sess.id)
        if r.kind == "not_found":
            raise ApiError(404, "not_found", "Not found")
        if r.kind == "conflict":
            raise ApiError(409, "conflict", "This request is no longer pending", {"reason": r.reason})
        return {"confirmation_id": body.confirmation_id, "outcome": r.outcome}

    @app.get("/api/task/{task_id}")
    async def get_task(task_id: str, request: Request):
        sess = session_of(request)
        plan = tm.get_plan(task_id) if tm.owns(task_id, sess.id) else None
        if plan is None:
            raise ApiError(404, "not_found", "Not found")
        return strip_grant_keys(plan.model_dump(mode="json"))

    @app.post("/api/task/{task_id}/cancel")
    async def cancel_task(task_id: str, request: Request):
        sess = session_of(request)
        if not tm.owns(task_id, sess.id):
            raise ApiError(404, "not_found", "Not found")
        await tm.cancel(task_id)
        plan = tm.get_plan(task_id)
        return {"correlation_id": task_id, "status": plan.status if plan else "cancelled"}

    @app.websocket("/ws/events")
    async def events(ws: WebSocket):
        origin_ok = sessions.origin_allowed(ws.headers.get("origin")) and sessions.host_allowed(ws.headers.get("host"))
        sess = sessions.get(ws.cookies.get(COOKIE)) if origin_ok else None
        await ws.accept()
        if sess is None:
            await ws.close(code=4401 if origin_ok else 4403)
            return
        try:
            hello = json.loads(await asyncio.wait_for(ws.receive_text(), 3))
        except TimeoutError:
            await ws.close(code=4401)
            return
        except (ValueError, KeyError, RuntimeError):
            await ws.close(code=1007)
            return
        pl = hello.get("payload", {}) if isinstance(hello, dict) else {}
        if not isinstance(hello, dict) or hello.get("type") != "hello" or not sessions.csrf_ok(sess, pl.get("csrf_token")) or pl.get("role") != "demo":
            await ws.close(code=4403)
            return
        if not hub.connect(ws, sess.id):
            await ws.close(code=1008)
            return
        try:
            await hub.replay(ws, sess.id)
            while True:
                try:
                    msg = json.loads(await ws.receive_text())
                except ValueError:
                    await ws.close(code=1007)
                    return
                sessions.get(sess.id)  # touch
                kind = msg.get("type") if isinstance(msg, dict) else None
                if kind == "ping":
                    await ws.send_json(envelope("pong", {}))  # reply to the pinging socket only
                elif kind == "pong":
                    continue
                elif kind == "control" and (msg.get("payload") or {}).get("action") == "cancel_task":
                    await tm.cancel_for_owner(sess.id)
                else:
                    await ws.close(code=4403)  # demo sessions may send only hello, cancel_task, ping/pong
                    return
        except Exception:
            pass
        finally:
            hub.disconnect(ws, sess.id)

    for name, folder in (("assets", ROOT / "assets"),):
        if folder.is_dir():
            app.mount(f"/{name}", StaticFiles(directory=folder), name=name)
    if (ROOT / "demo").is_dir():
        app.mount("/", StaticFiles(directory=ROOT / "demo", html=True), name="demo")
    return app


_app: FastAPI | None = None


def __getattr__(name: str) -> Any:
    global _app
    if name == "app":
        if _app is None:
            _app = create_app()
        return _app
    raise AttributeError(name)
