"""Local Windows desktop app (plan 2.1, 8.1). Loopback only, launch-token sessions (dashboard, overlay).

Wires: voice gateway -> input router -> Fusion EventSync -> TaskManager/orchestrator -> McpServer (SafetyGate) ->
live tools; camera/gesture engine; PresenceController -> ghost; confirmation -> card window / dashboard.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import pathlib
import threading
import time
import traceback
from typing import Any

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from backend.config import Settings
from backend.core import event_bus as eb
from backend.core.input_router import InputRejected, InputRouter
from backend.core.presence import PresenceController
from backend.core.types import ModuleStatus
from backend.core.ws_hub import WsHub, envelope
from backend.execution.browser import BrowserSession
from backend.fusion.event_sync import EventSync
from backend.llm.gemini_client import GeminiClient, Transport
from backend.mcp_server.server import McpServer
from backend.orchestrator.task_manager import TaskManager
from backend.security.audit import strip_grant_keys
from backend.security.click_lock import ClickLock
from backend.security.confirmation import ConfirmationRegistry
from backend.security.estop import EmergencyStop
from backend.security.local_session import LocalSession, LocalSessionManager
from backend.security.local_settings import LocalSettings
from backend.security.permissions import SafetyGate
from backend.security.privacy import CONSENT_FLAGS, ConsentStore, EgressGuard
from backend.voice.local_listener import LocalListener
from backend.voice.pointer_commands import PointerActions
from backend.voice.pointer_commands import parse as parse_pointer
from backend.voice.voice_gateway import VoiceGateway

log = logging.getLogger("whisphand.local")
ROOT = pathlib.Path(__file__).resolve().parent.parent
COOKIE, CSRF_HEADER, VERSION = "wh_session", "x-whisphand-csrf", "0.1.0"
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "media-src 'self'; font-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict | None = None) -> None:
        self.status, self.code, self.message, self.details = status, code, message, details


class _Owners:
    target: TaskManager | None = None

    def register(self, t, s):
        self.target.register(t, s)  # type: ignore[union-attr]

    def owner_of(self, t):
        return self.target.owner_of(t) if self.target else None

    def forget(self, t):
        self.target.forget(t)  # type: ignore[union-attr]


class ConfirmBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation_id: str
    correlation_id: str
    step_index: int
    approved: bool


class ConsentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    flag: str
    value: bool


class TaskBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str


def create_local_app(s: Settings, transport: Transport | None = None, start_hardware: bool = True,
                     browser: BrowserSession | None = None) -> FastAPI:
    bus = eb.EventBus()
    consent = ConsentStore()
    settings = LocalSettings(consent)
    egress = EgressGuard(consent)
    owners = _Owners()
    registry = ConfirmationRegistry(s, bus, owners)
    estop = EmergencyStop(bus, registry.cancel_all)
    gate = SafetyGate(registry, estop)
    gemini = GeminiClient(s, egress, spend=None, transport=transport)
    lock = ClickLock()
    sessions = LocalSessionManager(s.port)
    desktop_busy = {"n": 0}

    async def publish_browser(st) -> None:
        await bus.publish(eb.EVT_BROWSER_STATUS, st.model_dump())

    browser = browser or BrowserSession(publish_browser)

    def mcp_factory(tm: TaskManager) -> McpServer:
        if s.tool_mode == "live":
            from backend.mcp_server.tools import LiveDeps, build_live_handlers

            handlers = build_live_handlers(LiveDeps(browser, registry, tm, bus, s.search_url_template))
        else:
            from backend.demo.adapter import Mailbox
            from backend.demo.store import DemoStore
            from backend.mcp_server.simulated import SimulatedDeps, build_simulated_handlers

            store = DemoStore(s)
            store.open_session("local")

            class _LocalOwners:
                def owner_of(self, t):
                    return "local" if t in tm._owners else None

            handlers = build_simulated_handlers(SimulatedDeps(store, Mailbox(), registry, _LocalOwners(), s.search_url_template))  # type: ignore[arg-type]
        return McpServer(gate, handlers, tm.token_for)

    tm = TaskManager(s, bus, mcp_factory, gate, registry, gemini, consent)
    owners.target = tm
    router = InputRouter(s, bus, estop, None)

    # -- status ----------------------------------------------------------------------------------
    camera = None
    modules: dict[str, dict[str, Any]] = {
        "gesture": ModuleStatus(state="off").model_dump(), "voice": ModuleStatus(state="starting").model_dump(),
        "fusion": ModuleStatus(state="ready").model_dump(), "orchestrator": ModuleStatus(state="ready").model_dump(),
        "security": ModuleStatus(state="ready").model_dump(),
        "execution": ModuleStatus(state="ready", detail=s.tool_mode).model_dump(),
        "llm": ModuleStatus(state="ready" if s.gemini_key_value and s.gemini_model else "error",
                            detail=None if s.gemini_key_value and s.gemini_model else "gemini_not_configured").model_dump(),
    }

    # Why gesture control was last turned off by WhispHand itself (shown next to the checkbox; cleared on re-arm).
    disarm: dict[str, Any] = {"reason": None, "at": None}

    def note_disarm(reason: str) -> None:
        disarm.update(reason=reason, at=time.time())

    def status_body(_: str | None = None) -> dict[str, Any]:
        if camera is not None:
            modules["gesture"] = camera.status.model_dump()
        return {"version": VERSION, "mode": "local", "modules": modules, "settings": settings.snapshot(),
                "consent": consent.state(None).model_dump(),
                "estop": {"engaged": estop.engaged, "since": estop.since, "source": estop.source},
                "browser": browser.status.model_dump(), "speech_mode": settings.get("speech_mode"),
                "speech_engine": "local_vosk" if listener_box["l"] is not None and listener_box["l"].running() else "browser",
                "tool_mode": s.tool_mode,
                "click_lock": {"locked": lock.locked, "reasons": lock.reasons},
                "gesture_disarm": dict(disarm)}

    hub = WsHub(s, bus, status_body, registry.pending_for_session)

    async def broadcast(type_: str, payload: dict[str, Any]) -> None:
        await hub.send_to_session(None, type_, payload)

    presence = PresenceController(bus, lambda st: broadcast("whisp_state", st))

    # -- spoken pointer control (same gates as the gesture mouse) ----------------------------------
    mouse_holder: dict[str, Any] = {"m": None}

    def pointer_mouse():
        if mouse_holder["m"] is None:
            from backend.vision.cursor_controller import PyAutoGuiMouse

            mouse_holder["m"] = PyAutoGuiMouse()
        return mouse_holder["m"]

    pointer = PointerActions(pointer_mouse, lambda: bool(settings.get("gesture_control_armed")), lambda: lock.locked,
                             lambda: estop.engaged, lambda: desktop_busy["n"] > 0)

    async def pointer_hook(text: str) -> bool:
        cmd = parse_pointer(text)
        if cmd is None:
            return False
        ok, msg = await asyncio.get_running_loop().run_in_executor(None, pointer.run, cmd)
        await bus.publish(eb.EVT_ACTIVITY, {"kind": "system", "level": "info" if ok else "warn", "message": msg,
                                            "data": {"code": "pointer_" + cmd.kind}, "correlation_id": None, "session_id": None})
        gateway.end_session()
        await bus.publish(eb.EVT_VOICE_CONTROL, {"signal": "dismiss"})   # back to idle: the ghost does not wait
        return True

    gateway = VoiceGateway(bus, router.submit_voice, settings, consent, estop, broadcast, pointer=pointer_hook)

    async def end_wake_on_terminal(p: dict[str, Any]) -> None:
        if (p.get("plan") or {}).get("status") in ("completed", "failed", "cancelled"):
            gateway.end_session()

    bus.subscribe(eb.EVT_TASK_UPDATE, end_wake_on_terminal)

    async def voice_control(action: str) -> None:
        """Spoken or panel control actions (also used by the on-device listener)."""
        if action == "estop":
            await estop.engage("voice_or_hotkey")
            await tm.cancel_all()
        elif action == "cancel_task":
            if tm.active_count() == 0:   # "Hey Whisp, cancel" with nothing running: say so and close the ghost
                await activity("Nothing to cancel.")
                await gateway.control("dismiss")
            else:
                await bus.publish(eb.EVT_TASK_CANCEL, {"task_id": None, "all": False, "reason": "cancel", "session_id": None})
        elif action in ("wake", "dismiss"):
            if action == "dismiss" and presence.state == "confirming":
                await bus.publish(eb.EVT_TASK_CANCEL, {"task_id": None, "all": False, "reason": "cancel", "session_id": None})
            await gateway.control(action)

    async def activity(message: str, level: str = "info", code: str = "voice") -> None:
        await bus.publish(eb.EVT_ACTIVITY, {"kind": "system", "level": level, "message": message, "data": {"code": code},
                                            "correlation_id": None, "session_id": None})

    DROP_TEXT = {"no_wake_session": 'the listening window had closed: say "Hey Whisp" first',
                 "estop": "emergency stop is engaged", "mic_disabled": "the microphone is turned off",
                 "empty_or_long": "it was empty or too long", "schema": "it could not be read",
                 "cloud_without_consent": "cloud speech is not allowed"}

    async def listener_final(ev: dict) -> str:
        """On-device speech -> the SAME VoiceGateway checks as before; a refused command says why in the UI."""
        r = await gateway.on_voice_event(ev, "dashboard")
        if ev.get("is_final") and r in DROP_TEXT:
            await activity(f'Heard "{ev.get("transcript", "")[:80]}" but did not use it: {DROP_TEXT[r]}.', "warn")
        return r

    def listener_notice(kind: str, text: str) -> None:   # listener thread
        msg = {"ignored": f'Heard "{text[:40]}": ignored (a single word is not a command; say the whole command).'}.get(kind, text)
        try:
            bus.publish_threadsafe(eb.EVT_ACTIVITY, {"kind": "system", "level": "warn" if kind == "mic_error" else "info",
                                                     "message": msg, "data": {"code": "voice_" + kind},
                                                     "correlation_id": None, "session_id": None})
        except RuntimeError:
            pass

    listener_box: dict[str, Any] = {"l": None}

    def voice_status_from_listener(state: str, detail: str | None) -> None:
        modules["voice"] = ModuleStatus(state=state, detail=detail).model_dump()
        try:
            bus.publish_threadsafe(eb.EVT_MODULE_STATUS, {"module": "voice", "status": modules["voice"]})
        except RuntimeError:
            pass

    def start_listener() -> None:
        if not start_hardware or not LocalListener.available():
            return
        if listener_box["l"] is None:
            listener_box["l"] = LocalListener(
                bus._loop, listener_final, lambda ev: gateway.on_voice_event(ev, "dashboard"),
                voice_control, gateway.wake_active, voice_status_from_listener, lambda: bool(settings.get("wake_word_enabled")),
                task_active=lambda: tm.active_count() > 0, notice=listener_notice)
        if settings.get("mic_enabled"):
            listener_box["l"].start()

    def stop_listener() -> None:
        if listener_box["l"] is not None:
            listener_box["l"].stop()

    # -- fusion ----------------------------------------------------------------------------------
    async def fusion_emit(mi) -> None:
        await bus.publish(eb.EVT_MULTIMODAL_INPUT, {"input": mi})
        await bus.publish(eb.EVT_FUSION_HOLD, {"state": "emitted"})

    async def hold_started() -> None:
        await bus.publish(eb.EVT_FUSION_HOLD, {"state": "started"})

    fusion = EventSync(fusion_emit, hold_started)
    bus.subscribe(eb.EVT_GESTURE, lambda p: fusion.on_gesture(p["event"]))
    bus.subscribe(eb.EVT_VOICE, lambda p: fusion.on_voice(p["event"]))
    bus.subscribe(eb.EVT_FUSION_CLEAR, lambda p: fusion.clear())

    # -- events to the UI and safety side effects ------------------------------------------------
    async def on_gesture_ui(p):
        ev = p["event"]
        await broadcast("gesture_event", {"type": ev.type, "position": list(ev.position or ()), "timestamp": ev.timestamp})

    async def on_cursor(p):
        await broadcast("cursor_state", p)

    async def on_status_change(_p):
        await broadcast("system_status", status_body())

    async def on_conf_req(_p):
        lock.acquire("confirmation_pending")
        await on_status_change(_p)

    async def on_conf_res(_p):
        lock.release("confirmation_pending")
        await on_status_change(_p)

    async def on_estop(p):
        if p.get("engaged"):
            lock.clear("estop")
            lock.acquire("estop")
            if settings.values.get("gesture_control_armed"):
                note_disarm(f"emergency stop ({p.get('source') or 'engaged'})")
            settings.values["gesture_control_armed"] = False  # e-stop disarms gestures; re-arm is explicit
        else:
            lock.clear("estop")
        await on_status_change(p)

    async def on_desktop(p):
        desktop_busy["n"] = max(0, desktop_busy["n"] + (1 if p.get("active") else -1))

    async def on_module(p):
        if p.get("module") in modules:
            modules[p["module"]] = p["status"]
        await on_status_change(p)

    bus.subscribe(eb.EVT_GESTURE, on_gesture_ui)
    bus.subscribe(eb.EVT_CURSOR_STATE, on_cursor)
    bus.subscribe(eb.EVT_CONFIRMATION_REQUESTED, on_conf_req)
    bus.subscribe(eb.EVT_CONFIRMATION_RESOLVED, on_conf_res)
    bus.subscribe(eb.EVT_ESTOP, on_estop)
    bus.subscribe(eb.EVT_DESKTOP_ACTION, on_desktop)
    bus.subscribe(eb.EVT_MODULE_STATUS, on_module)
    for t in (eb.EVT_SETTINGS_CHANGED, eb.EVT_BROWSER_STATUS):
        bus.subscribe(t, on_status_change)

    camera_lock = threading.Lock()   # the background start and a settings toggle may overlap at startup

    def start_camera():
        if not start_hardware:
            return
        with camera_lock:
            _start_camera_locked()

    def _start_camera_locked():
        nonlocal camera
        if camera is None:
            from backend.vision.camera_manager import CameraManager
            from backend.vision.cursor_controller import PyAutoGuiMouse

            def fist_pause() -> None:  # camera thread: a held fist disarms gesture control (re-arm is explicit)
                settings.values["gesture_control_armed"] = False
                note_disarm("you held a fist for 1.5 s (the gesture pause)")
                log.warning("gesture control disarmed: fist held")
                bus.publish_threadsafe(eb.EVT_ACTIVITY, {"kind": "system", "level": "warn", "data": {"code": "gesture_paused"},
                                                         "message": "Fist held: gesture control paused. Re-arm it to continue.",
                                                         "correlation_id": None, "session_id": None})
                bus.publish_threadsafe(eb.EVT_SETTINGS_CHANGED, {"key": "gesture_control_armed", "value": False, "session_id": None})

            camera = CameraManager(bus, PyAutoGuiMouse(), lambda: settings.get("gesture_control_armed") and not estop.engaged,
                                   lambda: lock.locked, lambda: desktop_busy["n"] > 0,
                                   tuning=settings.tuning, on_fist_hold=fist_pause)
        if settings.get("camera_enabled"):   # checked after the slow construction: a toggle-off meanwhile wins
            camera.start()

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI):
        bus._loop = asyncio.get_running_loop()
        # Camera setup (PyAutoGUI import, camera manager) runs in the background: the server answers without waiting.
        cam_start = asyncio.get_running_loop().run_in_executor(None, start_camera)
        cam_start.add_done_callback(
            lambda f: f.cancelled() or f.exception() is None or log.error("camera start failed (%s)", type(f.exception()).__name__))
        start_listener()
        yield
        # shutdown: release the microphone and the camera (after a still-running camera start has finished)
        await asyncio.get_running_loop().run_in_executor(None, stop_listener)
        with contextlib.suppress(Exception):
            await cam_start
        if camera is not None:
            await asyncio.get_running_loop().run_in_executor(None, camera.stop)
        await browser.close()

    app = FastAPI(title="WhispHand", version=VERSION, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.parts = dict(settings=s, bus=bus, consent=consent, local_settings=settings, registry=registry, estop=estop,
                           gate=gate, tm=tm, sessions=sessions, router=router, hub=hub, presence=presence, gateway=gateway,
                           fusion=fusion, lock=lock, browser=browser, camera=lambda: camera,
                           listener=lambda: listener_box["l"], pointer_mouse=mouse_holder, voice_control=voice_control)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        if path != "/healthz" and not sessions.host_allowed(request.headers.get("host")):
            resp: Response = _err(ApiError(403, "forbidden", "Request blocked"))
        elif request.method not in ("GET", "HEAD") and path.startswith("/api/") and not sessions.origin_allowed(request.headers.get("origin")):
            resp = _err(ApiError(403, "forbidden", "Request blocked"))
        else:
            resp = await call_next(request)
        resp.headers["Content-Security-Policy"] = CSP
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Cache-Control"] = "no-store"
        return resp

    def _err(e: ApiError) -> JSONResponse:
        body: dict[str, Any] = {"error": {"code": e.code, "message": e.message}}
        if e.details:
            body["error"]["details"] = e.details
        return JSONResponse(body, status_code=e.status)

    @app.exception_handler(ApiError)
    async def _api(_: Request, e: ApiError):
        return _err(e)

    @app.exception_handler(RequestValidationError)
    async def _val(_: Request, e: RequestValidationError):
        return _err(ApiError(422, "invalid_request", "The request was not accepted"))

    def sess(request: Request, roles: tuple[str, ...] = ("dashboard", "overlay")) -> LocalSession:
        se = sessions.get(request.cookies.get(COOKIE))
        if se is None:
            raise ApiError(401, "unauthenticated", "Session required")
        if request.method not in ("GET", "HEAD") and not sessions.csrf_ok(se, request.headers.get(CSRF_HEADER)):
            raise ApiError(403, "forbidden", "Request blocked")
        if se.role not in roles:
            raise ApiError(403, "forbidden", "Not allowed for this window")
        return se

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok", "mode": "local", "version": VERSION}

    @app.post("/api/session")
    async def create_session(request: Request):
        try:
            body = await request.json()
        except ValueError:
            body = {}
        se = sessions.exchange(body.get("launch_token") if isinstance(body, dict) else None, request.headers.get("origin"))
        if se is None:
            raise ApiError(401, "unauthenticated", "Session could not start")
        resp = JSONResponse({"csrf_token": se.csrf, "role": se.role, "expires_at": se.created + 12 * 3600})
        resp.set_cookie(COOKIE, se.id, httponly=True, samesite="strict", path="/")  # loopback http: no Secure (plan 7.11)
        return resp

    @app.get("/api/status")
    async def status(request: Request):
        sess(request)
        return status_body()

    @app.get("/api/settings")
    async def get_settings(request: Request):
        sess(request)
        return settings.snapshot()

    @app.post("/api/settings")
    async def post_settings(request: Request):
        sess(request, ("dashboard",))
        try:
            body = await request.json()
        except ValueError:
            raise ApiError(422, "invalid_request", "The request was not accepted") from None
        if not isinstance(body, dict):
            raise ApiError(422, "invalid_request", "The request was not accepted")
        for k, v in body.items():
            if k == "gesture_control_armed" and v is True and estop.engaged:
                raise ApiError(423, "estop_engaged", "Emergency stop is engaged")
            if k == "speech_mode" and v == "cloud_allowed" and not consent.get("cloud_speech"):
                raise ApiError(403, "forbidden", "Cloud speech needs your consent first")
            try:
                settings.update(k, v)
            except ValueError:
                raise ApiError(422, "invalid_request", "The request was not accepted") from None
            if k == "gesture_control_armed":
                if v:
                    disarm.update(reason=None, at=None)
                else:
                    note_disarm("you turned it off")
            await bus.publish(eb.EVT_SETTINGS_CHANGED, {"key": k, "value": v, "session_id": None})
            if k == "camera_enabled":
                await asyncio.get_running_loop().run_in_executor(None, (start_camera if v else (camera.stop if camera else (lambda: None))))
            if k == "mic_enabled":
                await asyncio.get_running_loop().run_in_executor(None, start_listener if v else stop_listener)
        return settings.snapshot()

    @app.post("/api/settings/consent")
    async def post_consent(request: Request, body: ConsentBody):
        sess(request, ("dashboard",))
        if body.flag not in CONSENT_FLAGS:
            raise ApiError(422, "invalid_request", "Unknown consent flag")
        st = consent.set(body.flag, body.value, None)
        if body.flag == "cloud_speech" and not body.value and settings.get("speech_mode") == "cloud_allowed":
            settings.update("speech_mode", "local_only")
        settings.save()
        await bus.publish(eb.EVT_SETTINGS_CHANGED, {"key": f"consent.{body.flag}", "value": body.value, "session_id": None})
        return st.model_dump()

    @app.post("/api/task", status_code=202)
    async def post_task(request: Request, body: TaskBody):
        sess(request, ("dashboard",))
        if estop.engaged:
            raise ApiError(423, "estop_engaged", "Emergency stop is engaged")
        if tm.is_busy(None):
            raise ApiError(409, "conflict", "A task is already running", {"reason": "busy"})
        try:
            res = await router.submit_typed(body.text, None, None)
        except InputRejected as r:
            if r.reason == "estop_engaged":
                raise ApiError(423, "estop_engaged", "Emergency stop is engaged") from None
            raise ApiError(422, "invalid_request", "The request was not accepted") from None
        return {"correlation_id": res.correlation_id, "utterance_id": res.utterance_id}

    @app.post("/api/task/confirm")
    async def confirm(request: Request, body: ConfirmBody):
        sess(request)
        if estop.engaged:
            raise ApiError(423, "estop_engaged", "Emergency stop is engaged")
        r = await registry.resolve(body.confirmation_id, body.correlation_id, body.step_index, body.approved, None)
        if r.kind == "not_found":
            raise ApiError(404, "not_found", "Not found")
        if r.kind == "conflict":
            raise ApiError(409, "conflict", "This request is no longer pending", {"reason": r.reason})
        return {"confirmation_id": body.confirmation_id, "outcome": r.outcome}

    @app.get("/api/task/{task_id}")
    async def get_task(task_id: str, request: Request):
        sess(request)
        plan = tm.get_plan(task_id)
        if plan is None:
            raise ApiError(404, "not_found", "Not found")
        return strip_grant_keys(plan.model_dump(mode="json"))

    @app.post("/api/task/{task_id}/cancel")
    async def cancel(task_id: str, request: Request):
        sess(request)
        if tm.get_plan(task_id) is None:
            raise ApiError(404, "not_found", "Not found")
        await tm.cancel(task_id)
        plan = tm.get_plan(task_id)
        return {"correlation_id": task_id, "status": plan.status if plan else "cancelled"}

    @app.post("/api/estop")
    async def estop_on(request: Request):
        sess(request)
        await estop.engage("ui")
        await tm.cancel_all()
        return {"engaged": True, "since": estop.since, "source": estop.source}

    @app.post("/api/estop/reset")
    async def estop_off(request: Request):
        sess(request, ("dashboard",))
        await estop.reset()
        return {"engaged": False}

    @app.get("/api/browser/status")
    async def browser_status(request: Request):
        sess(request)
        return browser.status.model_dump()

    @app.post("/api/browser/setup", status_code=202)
    async def browser_setup(request: Request):
        sess(request, ("dashboard",))
        return (await browser.setup()).model_dump()

    @app.websocket("/ws/events")
    async def events(ws: WebSocket):
        ok = sessions.origin_allowed(ws.headers.get("origin")) and sessions.host_allowed(ws.headers.get("host"))
        se = sessions.get(ws.cookies.get(COOKIE)) if ok else None
        await ws.accept()
        if se is None:
            await ws.close(code=4401 if ok else 4403)
            return
        try:
            hello = json.loads(await asyncio.wait_for(ws.receive_text(), 3))
        except TimeoutError:
            await ws.close(code=4401)
            return
        except (ValueError, RuntimeError):
            await ws.close(code=1007)
            return
        pl = hello.get("payload", {}) if isinstance(hello, dict) else {}
        if not isinstance(hello, dict) or hello.get("type") != "hello" or not sessions.csrf_ok(se, pl.get("csrf_token")) or pl.get("role") != se.role:
            await ws.close(code=4403)
            return
        hub.connect(ws, None)
        try:
            await hub.replay(ws, None)
            await ws.send_json(envelope("whisp_state", presence.snapshot()))
            while True:
                try:
                    msg = json.loads(await ws.receive_text())
                except ValueError:
                    await ws.close(code=1007)
                    return
                kind = msg.get("type") if isinstance(msg, dict) else None
                payload = (msg.get("payload") or {}) if isinstance(msg, dict) else {}
                if kind == "ping":
                    await ws.send_json(envelope("pong", {}))
                elif kind == "pong":
                    continue
                elif kind == "control":
                    action = payload.get("action")
                    if action in ("estop", "cancel_task"):
                        await voice_control(action)
                    elif se.role != "dashboard":
                        await ws.close(code=4403)
                        return
                    elif action in ("wake", "dismiss"):
                        await voice_control(action)
                    elif action == "ui_lock":
                        lock.acquire("consent_dialog")
                    elif action == "ui_unlock":
                        lock.release("consent_dialog")
                elif kind == "voice_event":
                    await gateway.on_voice_event(payload, se.role)
                elif kind == "voice_status":
                    if listener_box["l"] is not None and listener_box["l"].running():
                        continue   # the on-device listener owns the voice status
                    st = payload.get("state")
                    modules["voice"] = ModuleStatus(state="ready" if st in ("wake_listening", "command_listening") else ("off" if st == "off" else "degraded"),
                                                    detail=str(payload.get("speech_mode") or "")[:20] or None).model_dump()
                    await on_status_change({})
                else:
                    await ws.close(code=4403)
                    return
        except WebSocketDisconnect:
            pass
        except Exception as exc:  # a handler failure must be visible, not a silent socket drop
            # Type and frames only: an exception message (e.g. a ValidationError) may echo a transcript.
            log.error("ws/events handler failed (%s)\n%s", type(exc).__name__, "".join(traceback.format_tb(exc.__traceback__)))
        finally:
            hub.disconnect(ws, None)

    @app.get("/")
    async def root():
        return RedirectResponse("/app/")

    for name in ("assets", "overlay", "app"):
        folder = ROOT / ("overlay/renderer" if name == "overlay" else ("local_ui" if name == "app" else name))
        if folder.is_dir():
            app.mount(f"/{name}", StaticFiles(directory=folder, html=True), name=name)
    return app
