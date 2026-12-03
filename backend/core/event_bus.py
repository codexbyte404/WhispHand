"""In-process pub/sub with the closed topic set of plan 7.10. Publishing an unknown topic is an error."""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections import defaultdict
from collections.abc import Callable
from typing import Any

log = logging.getLogger("whisphand.bus")

EVT_GESTURE = "gesture.event"
EVT_CURSOR_STATE = "cursor.state"
EVT_VOICE = "voice.event"
EVT_VOICE_CONTROL = "voice.control"
EVT_FUSION_HOLD = "fusion.hold"
EVT_MULTIMODAL_INPUT = "fusion.input"
EVT_FUSION_CLEAR = "fusion.clear"
EVT_TASK_CANCEL = "task.cancel"
EVT_TASK_UPDATE = "task.update"
EVT_ACTIVITY = "activity"
EVT_CONFIRMATION_REQUESTED = "confirmation.requested"
EVT_CONFIRMATION_RESOLVED = "confirmation.resolved"
EVT_ESTOP = "estop.changed"
EVT_CLICK_LOCK_CHANGED = "clicklock.changed"
EVT_SETTINGS_CHANGED = "settings.changed"
EVT_MODULE_STATUS = "module.status"
EVT_BROWSER_STATUS = "browser.status"
EVT_DESKTOP_ACTION = "desktop.action"

TOPICS: frozenset[str] = frozenset(
    v for k, v in dict(globals()).items() if k.startswith("EVT_") and isinstance(v, str)
)


class UnknownTopic(ValueError):
    pass


Handler = Callable[[dict[str, Any]], Any]


class EventBus:
    def __init__(self) -> None:
        self._subs: dict[str, list[Handler]] = defaultdict(list)
        self._loop: asyncio.AbstractEventLoop | None = None

    def subscribe(self, topic: str, handler: Handler) -> None:
        if topic not in TOPICS:
            raise UnknownTopic(topic)
        self._subs[topic].append(handler)

    async def publish(self, topic: str, payload: dict[str, Any] | None = None) -> None:
        if topic not in TOPICS:
            raise UnknownTopic(topic)
        self._loop = asyncio.get_running_loop()
        for h in list(self._subs.get(topic, ())):
            try:
                res = h(payload or {})
                if inspect.isawaitable(res):
                    await res
            except Exception:  # a failing subscriber must never break the publisher
                log.exception("subscriber failed on %s", topic)

    def publish_threadsafe(self, topic: str, payload: dict[str, Any] | None = None) -> None:
        """For capture threads (later phases). Schedules the publish on the loop that last published."""
        if topic not in TOPICS:
            raise UnknownTopic(topic)
        if self._loop is None:
            raise RuntimeError("event loop not started")
        asyncio.run_coroutine_threadsafe(self.publish(topic, payload), self._loop)
