"""Local settings and consent persisted under %LOCALAPPDATA%\\WhispHand\\settings.json (plan 7.9). Never in the repo."""

from __future__ import annotations

import json
import os
import pathlib
from typing import Any

from backend.security.privacy import CONSENT_FLAGS, ConsentStore

DEFAULTS: dict[str, Any] = {
    "camera_enabled": True,
    "mic_enabled": True,
    "gesture_control_armed": False,  # default off (plan 7.9)
    "wake_word_enabled": True,
    "speech_mode": "local_only",
    # gesture calibration (dashboard "Calibrate" panel)
    "gesture_sensitivity": 1.6,   # central 1/x of the camera frame spans the screen
    "gesture_smoothing": 0.5,     # 0 raw .. 1 smoothest
    "pinch_threshold": 0.30,      # thumb-index distance / hand size that counts as a pinch
    "click_cooldown_ms": 400,
    "scroll_speed": 1.0,
}
RANGES: dict[str, tuple[float, float]] = {
    "gesture_sensitivity": (1.0, 3.0), "gesture_smoothing": (0.0, 1.0), "pinch_threshold": (0.15, 0.5),
    "click_cooldown_ms": (150, 2000), "scroll_speed": (0.2, 5.0),
}
TUNING_KEYS = tuple(RANGES)


def _coerce(key: str, value: Any) -> Any:
    """Type and range check. Floats accept whole numbers (JSON sends 1.0 as 1); bools are never numbers."""
    default = DEFAULTS[key]
    if isinstance(default, float) and type(value) is int:
        value = float(value)
    if type(value) is not type(default):
        raise ValueError("invalid setting")
    if key in RANGES and not (RANGES[key][0] <= value <= RANGES[key][1]):
        raise ValueError("invalid setting")
    return value


def data_dir() -> pathlib.Path:
    base = os.environ.get("LOCALAPPDATA") or str(pathlib.Path.home() / "AppData" / "Local")
    return pathlib.Path(base) / "WhispHand"


class LocalSettings:
    def __init__(self, consent: ConsentStore, path: pathlib.Path | None = None) -> None:
        self._consent = consent
        self._path = path or data_dir() / "settings.json"
        self.values: dict[str, Any] = dict(DEFAULTS)
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            for k in DEFAULTS:
                if k in raw:
                    try:
                        self.values[k] = _coerce(k, raw[k])
                    except ValueError:
                        pass
            for f in CONSENT_FLAGS:
                if raw.get("consent", {}).get(f) is True:
                    consent.set(f, True, None)
        except (OSError, ValueError):
            pass
        self.values["gesture_control_armed"] = False  # never armed at start-up
        if self.values["speech_mode"] == "cloud_allowed" and not consent.get("cloud_speech"):
            self.values["speech_mode"] = "local_only"

    def get(self, key: str) -> Any:
        return self.values[key]

    def snapshot(self) -> dict[str, Any]:
        return dict(self.values)

    def tuning(self) -> dict[str, Any]:
        return {k: self.values[k] for k in TUNING_KEYS}

    def update(self, key: str, value: Any) -> None:
        if key not in DEFAULTS:
            raise ValueError("invalid setting")
        value = _coerce(key, value)
        if key == "speech_mode" and value not in ("local_only", "cloud_allowed"):
            raise ValueError("invalid setting")
        self.values[key] = value
        self.save()

    def save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            data = {**{k: v for k, v in self.values.items() if k != "gesture_control_armed"},
                    "consent": self._consent.state(None).model_dump()}
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
            tmp.replace(self._path)
        except OSError:
            pass
