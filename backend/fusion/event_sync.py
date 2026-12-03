"""Fusion EventSync (multimodal-fusion spec, plan 2.2-2.3). Deterministic, no LLM, no network.

- Only `activate` and `click` gestures are accepted; everything else is ignored and counted.
- A final voice event pairs with the closest buffered gesture whose distance to the utterance interval is <= 2000 ms.
- Non-deictic voice with no eligible gesture is emitted immediately as voice_only.
- Deictic voice ("reply to this") with no eligible gesture is held up to 2000 ms for a pointing gesture.
- State is partitioned per session_id (None in local mode). E-stop clears everything without emitting.
"""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from backend.fusion.input_resolver import build_input, is_deictic
from backend.fusion.models import GestureEvent, MultimodalInput, VoiceEvent

WINDOW_MS = 2000
FUSION_GESTURE_TYPES = {"activate", "click"}
BUFFER_MAX = 8


def distance_s(g: GestureEvent, v: VoiceEvent) -> float:
    if v.started_at <= g.timestamp <= v.timestamp:
        return 0.0
    return min(abs(g.timestamp - v.started_at), abs(g.timestamp - v.timestamp))


def eligible(g: GestureEvent, v: VoiceEvent, window_ms: int = WINDOW_MS) -> bool:
    return distance_s(g, v) * 1000.0 <= window_ms  # explicit seconds -> ms, inclusive


@dataclass
class _Held:
    voice: VoiceEvent
    deadline: float
    timer: asyncio.TimerHandle | None = None


@dataclass
class _Partition:
    buffer: OrderedDict = field(default_factory=OrderedDict)  # event_id -> GestureEvent
    consumed: deque = field(default_factory=lambda: deque(maxlen=BUFFER_MAX))
    held: _Held | None = None
    newest: float = 0.0


Emit = Callable[[MultimodalInput], Awaitable[None]]


class EventSync:
    def __init__(self, emit: Emit, on_hold: Callable[[], Awaitable[None]] | None = None,
                 clock: Callable[[], float] = time.time, window_ms: int = WINDOW_MS) -> None:
        self._emit, self._on_hold, self._clock, self._window = emit, on_hold, clock, window_ms
        self._parts: dict[str | None, _Partition] = {}
        self.metrics = {"ignored_type": 0, "ignored_malformed": 0, "ignored_consumed": 0, "expired": 0, "holds": 0, "rejected_voice": 0}

    def _part(self, key: str | None) -> _Partition:
        return self._parts.setdefault(key, _Partition())

    # -- gestures ---------------------------------------------------------------------------
    async def on_gesture(self, g: GestureEvent) -> None:
        if g.type not in FUSION_GESTURE_TYPES:
            self.metrics["ignored_type"] += 1
            return
        if g.position is None or g.hand_landmarks is not None or not g.event_id:
            self.metrics["ignored_malformed"] += 1
            return
        p = self._part(g.session_id)
        if g.event_id in p.consumed:
            self.metrics["ignored_consumed"] += 1
            return
        old = p.buffer.get(g.event_id)
        if old is not None:  # re-emission of the same pointing episode refreshes its timestamp
            g = old.model_copy(update={"timestamp": max(old.timestamp, g.timestamp), "position": g.position})
        p.buffer[g.event_id] = g
        p.buffer.move_to_end(g.event_id)
        p.newest = max(p.newest, g.timestamp)
        self._evict(p, p.newest)
        if p.held and eligible(g, p.held.voice, self._window) and self._clock() <= p.held.deadline:
            held = p.held
            p.held = None
            if held.timer:
                held.timer.cancel()
            await self._fuse(p, held.voice, g)

    def _evict(self, p: _Partition, ref: float) -> None:
        for eid in [e for e, g in p.buffer.items() if (ref - g.timestamp) * 1000.0 > self._window]:
            del p.buffer[eid]
            self.metrics["expired"] += 1
        while len(p.buffer) > BUFFER_MAX:
            p.buffer.popitem(last=False)
            self.metrics["expired"] += 1

    # -- voice --------------------------------------------------------------------------------
    async def on_voice(self, v: VoiceEvent) -> None:
        if not v.is_final or not v.transcript.strip() or v.started_at > v.timestamp:
            self.metrics["rejected_voice"] += 1
            return
        p = self._part(v.session_id)
        if p.held is not None:  # one hold at a time: flush the earlier one as unresolved
            held, p.held = p.held, None
            if held.timer:
                held.timer.cancel()
            await self._emit_one(build_input(held.voice, None, self._clock(), target_unresolved=True))
        cands = [g for g in p.buffer.values() if eligible(g, v, self._window)]
        if cands:
            best = min(cands, key=lambda g: (distance_s(g, v), -g.timestamp))
            await self._fuse(p, v, best)
            self._evict(p, v.started_at)
            return
        if is_deictic(v.transcript):
            self.metrics["holds"] += 1
            held = _Held(v, self._clock() + self._window / 1000.0)
            p.held = held
            try:
                held.timer = asyncio.get_running_loop().call_later(self._window / 1000.0 + 0.01, lambda: asyncio.ensure_future(self.poll(v.session_id)))
            except RuntimeError:
                held.timer = None
            if self._on_hold:
                await self._on_hold()
            return
        await self._emit_one(build_input(v, None, self._clock()))
        self._evict(p, v.started_at)

    async def poll(self, key: str | None = None) -> None:
        p = self._parts.get(key)
        if p and p.held and self._clock() > p.held.deadline:
            held, p.held = p.held, None
            await self._emit_one(build_input(held.voice, None, self._clock(), target_unresolved=True))

    async def _fuse(self, p: _Partition, v: VoiceEvent, g: GestureEvent) -> None:
        p.buffer.pop(g.event_id, None)
        p.consumed.append(g.event_id)
        await self._emit_one(build_input(v, g, self._clock()))

    async def _emit_one(self, mi: MultimodalInput) -> None:
        await self._emit(mi)

    def clear(self) -> None:
        for p in self._parts.values():
            if p.held and p.held.timer:
                p.held.timer.cancel()
        self._parts.clear()
