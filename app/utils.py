from __future__ import annotations

import hashlib
from datetime import datetime, timezone


def normalize_text(s: str) -> str:
    return " ".join((s or "").strip().split())


def sha256_hex(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso_z(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")
