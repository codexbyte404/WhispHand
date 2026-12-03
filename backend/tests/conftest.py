from __future__ import annotations

from dataclasses import dataclass

import pytest

from backend.config import Settings
from backend.core import event_bus as eb
from backend.core.types import CancellationToken
from backend.demo.adapter import Mailbox
from backend.demo.limits import DemoLimiter
from backend.demo.store import DemoStore
from backend.mcp_server.server import McpServer
from backend.mcp_server.simulated import SimulatedDeps, build_simulated_handlers
from backend.security.confirmation import ConfirmationRegistry
from backend.security.estop import EmergencyStop
from backend.security.permissions import SafetyGate
from backend.security.privacy import ConsentStore, EgressGuard
from backend.security.session import SessionManager

KEY = "CANARY-KEY-123"


def demo_settings(**kw) -> Settings:
    base = dict(
        whisphand_mode="demo", bind_host="0.0.0.0", allowed_hosts="demo.test,testserver",
        allowed_origins="https://demo.test,https://testserver", gemini_api_key=KEY, gemini_model="test-model",
    )
    base.update(kw)
    return Settings(_env_file=None, **base)


class FakeOwners:
    def __init__(self) -> None:
        self.m: dict[str, str | None] = {}

    def register(self, task_id, session_id):
        self.m[task_id] = session_id

    def owner_of(self, task_id):
        return self.m.get(task_id)

    def forget(self, task_id):
        self.m.pop(task_id, None)


@dataclass
class Rig:
    settings: Settings
    bus: eb.EventBus
    owners: FakeOwners
    registry: ConfirmationRegistry
    estop: EmergencyStop
    gate: SafetyGate
    store: DemoStore
    mailbox: Mailbox
    server: McpServer
    tokens: dict
    consent: ConsentStore
    egress: EgressGuard
    limiter: DemoLimiter
    sessions: SessionManager
    events: list

    def token(self, task_id: str) -> CancellationToken:
        return self.tokens.setdefault(task_id, CancellationToken())

    def new_task(self, task_id="t1", session="s1"):
        self.owners.register(task_id, session)
        if not self.store.has(session):
            self.store.open_session(session)
        return task_id


def make_rig(**kw) -> Rig:
    s = demo_settings(**kw)
    bus = eb.EventBus()
    events: list = []
    for topic in eb.TOPICS:
        bus.subscribe(topic, lambda p, t=topic: events.append((t, p)))
    owners = FakeOwners()
    registry = ConfirmationRegistry(s, bus, owners)
    estop = EmergencyStop(bus, registry.cancel_all)
    gate = SafetyGate(registry, estop)
    store, mailbox = DemoStore(s), Mailbox()
    handlers = build_simulated_handlers(SimulatedDeps(store, mailbox, registry, owners, s.search_url_template))
    tokens: dict = {}
    server = McpServer(gate, handlers, lambda tid: tokens.setdefault(tid, CancellationToken()))
    consent = ConsentStore()
    limiter = DemoLimiter(s)
    return Rig(s, bus, owners, registry, estop, gate, store, mailbox, server, tokens, consent, EgressGuard(consent),
               limiter, SessionManager(s, limiter), events)


@pytest.fixture
def rig() -> Rig:
    return make_rig()
