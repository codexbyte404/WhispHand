"""Audit log and grant hygiene (plan 7.6 rule 6). Lines carry kinds, ids and hash prefixes only."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

audit_log = logging.getLogger("whisphand.audit")
GRANT_KEYS = frozenset({"grant_id", "approval_grant_id"})


def strip_grant_keys(obj: Any) -> Any:
    """Recursively remove grant keys from anything that may be published, stored or logged."""
    if isinstance(obj, dict):
        return {k: strip_grant_keys(v) for k, v in obj.items() if k not in GRANT_KEYS}
    if isinstance(obj, list):
        return [strip_grant_keys(v) for v in obj]
    return obj


def audit(kind: str, **fields: Any) -> None:
    safe = strip_grant_keys(fields)
    for k, v in list(safe.items()):
        if isinstance(v, str) and k.endswith("hash"):
            safe[k] = v[:12]
    audit_log.info(json.dumps({"ts": round(time.time(), 3), "kind": kind, **safe}, default=str))
