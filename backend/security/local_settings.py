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
}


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
                if k in raw and type(raw[k]) is type(DEFAULTS[k]):
                    self.values[k] = raw[k]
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

    def update(self, key: str, value: Any) -> None:
        if key not in DEFAULTS or type(value) is not type(DEFAULTS[key]):
            raise ValueError("invalid setting")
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
