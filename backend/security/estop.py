"""Emergency stop (plan 8.3). In the MVP the operator-facing stop is the Cloud Run kill switch; this engine
exists so the gate and tasks honour a stop, and the local dashboard (post-MVP) can drive it."""

from __future__ import annotations

import time

from backend.core import event_bus as eb
from backend.security.audit import audit


class EmergencyStop:
    def __init__(self, bus: eb.EventBus, registry_cancel_all=None) -> None:
        self._bus = bus
        self._cancel_all = registry_cancel_all
        self.engaged = False
        self.since: float | None = None
        self.source: str | None = None

    def attach_registry(self, cancel_all) -> None:
        self._cancel_all = cancel_all

    async def engage(self, source: str) -> None:
        if self.engaged:
            return
        self.engaged, self.since, self.source = True, time.time(), source
        audit("estop_engaged", source=source)
        if self._cancel_all:
            await self._cancel_all()
        await self._bus.publish(eb.EVT_ESTOP, {"engaged": True, "source": source, "since": self.since})
        await self._bus.publish(
            eb.EVT_TASK_CANCEL, {"task_id": None, "all": True, "reason": "estop", "session_id": None}
        )
        await self._bus.publish(eb.EVT_FUSION_CLEAR, {})

    async def reset(self) -> None:
        self.engaged, self.since, self.source = False, None, None
        audit("estop_reset")
        await self._bus.publish(eb.EVT_ESTOP, {"engaged": False, "source": None, "since": None})
