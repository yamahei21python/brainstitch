"""Phase 2: `brainctl change create` 用の入力検証（未配線）。

Phase 1 の publish は必須分類を CLI で検証する。create（新規設定作成の
入口）も同じ分類セットを要求し、未知フィールドを拒否する。実行や git
操作は含めない純関数。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import change_policy  # noqa: E402

REQUIRED_FIELDS = ("scope", "source_kind", "impact", "approval", "urgency")
OPTIONAL_FIELDS = ("paths", "note", "ttl")
ALLOWED_FIELDS = frozenset(REQUIRED_FIELDS) | frozenset(OPTIONAL_FIELDS)


def validate_create_request(payload: dict, paths: list[str] | None = None) -> dict:
    """create 入力の形と分類を検証し、publish へ渡せる meta を返す。"""
    if not isinstance(payload, dict):
        raise change_policy.PolicyError("create payload must be an object")
    unknown = sorted(set(payload) - ALLOWED_FIELDS)
    if unknown:
        raise change_policy.PolicyError(
            "unknown create fields: " + ", ".join(unknown))
    missing = [k for k in REQUIRED_FIELDS if k not in payload]
    if missing:
        raise change_policy.PolicyError(
            "missing create fields: " + ", ".join(missing))
    effective_paths = paths if paths is not None else payload.get("paths") or []
    meta = change_policy.validate_change_request(
        payload["scope"], payload["source_kind"], payload["impact"],
        payload["approval"], payload["urgency"], list(effective_paths))
    for key in ("note", "ttl"):
        if payload.get(key):
            meta[key] = payload[key]
    return meta
