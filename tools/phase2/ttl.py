"""Phase 2: TTL 指定の正規化と期限判定（未配線）。

publish 時の自動 rollback で使う想定の純関数。TTL は meta の `ttl`
（例: "12h", "7d", "30m"）または絶対期限 `expires_at`（UTC ISO8601）で
表し、両方ある場合は早い方を採る。解釈できない TTL は無期限とせず
エラーにする（fail-closed）。
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

_DURATION = re.compile(r"^(\d+)\s*([mhd])$")
_UNIT = {"m": timedelta(minutes=1), "h": timedelta(hours=1),
         "d": timedelta(days=1)}


class TtlError(ValueError):
    pass


def parse_duration(value: str) -> timedelta:
    if not isinstance(value, str):
        raise TtlError("ttl must be a duration string like 12h / 7d / 30m")
    match = _DURATION.match(value.strip())
    if not match:
        raise TtlError(f"invalid ttl duration: {value!r}")
    amount, unit = int(match.group(1)), match.group(2)
    if amount <= 0:
        raise TtlError(f"ttl must be positive: {value!r}")
    return _UNIT[unit] * amount


def _parse_iso(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise TtlError(f"invalid expires_at: {value!r}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def resolve_expiry(meta: dict | None, created_at: str) -> datetime | None:
    """meta から期限を返す。TTL 指定が無ければ None。不正なら TtlError。"""
    meta = meta or {}
    created = _parse_iso(created_at) if created_at else \
        datetime.now(timezone.utc)
    candidates = []
    if meta.get("ttl"):
        candidates.append(created + parse_duration(meta["ttl"]))
    if meta.get("expires_at"):
        candidates.append(_parse_iso(str(meta["expires_at"])))
    return min(candidates) if candidates else None


def is_expired(meta: dict | None, created_at: str, now: str) -> bool:
    expiry = resolve_expiry(meta, created_at)
    if expiry is None:
        return False
    return _parse_iso(now) >= expiry
