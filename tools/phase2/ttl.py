"""Phase 2: TTL 指定の正規化と期限判定（未配線）。

publish 時の自動 rollback で使う想定の純関数。TTL は meta の `ttl`
（例: "12h", "7d", "30m"）または絶対期限 `expires_at`（UTC ISO8601）で
表し、両方ある場合は早い方を採る。キーが存在して不正値（空文字・0・
過大値・型違い）の場合は無期限にせず TtlError（fail-closed）。
TTL を使う場合は created_at 必須（欠落・非文字列は TtlError）。
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

_DURATION = re.compile(r"^(\d+)\s*([mhd])$")
_UNIT = {"m": timedelta(minutes=1), "h": timedelta(hours=1),
         "d": timedelta(days=1)}
_MAX_DAYS = 3650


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
    try:
        delta = _UNIT[unit] * amount
    except OverflowError as exc:
        raise TtlError(f"ttl too large: {value!r}") from exc
    if delta > timedelta(days=_MAX_DAYS):
        raise TtlError(f"ttl exceeds {_MAX_DAYS}d: {value!r}")
    return delta


def parse_timestamp(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise TtlError("timestamp must be a non-empty ISO string")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise TtlError(f"invalid timestamp: {value!r}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def resolve_expiry(meta: dict | None, created_at: str) -> datetime | None:
    """meta から期限を返す。TTL 指定が無ければ None。不正なら TtlError。"""
    meta = meta or {}
    has_ttl = "ttl" in meta
    has_expires = "expires_at" in meta
    if not has_ttl and not has_expires:
        return None
    candidates = []
    if has_ttl:
        if not isinstance(created_at, str) or not created_at.strip():
            raise TtlError("created_at required when ttl is set")
        created = parse_timestamp(created_at)
        try:
            delta = parse_duration(meta["ttl"])
            candidates.append(created + delta)
        except OverflowError as exc:
            raise TtlError("ttl overflow") from exc
    if has_expires:
        candidates.append(parse_timestamp(meta["expires_at"]))
    return min(candidates)


def is_expired(meta: dict | None, created_at: str, now: str) -> bool:
    expiry = resolve_expiry(meta, created_at)
    if expiry is None:
        return False
    return parse_timestamp(now) >= expiry
