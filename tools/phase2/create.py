"""Phase 2: `brainctl change create` 用の入力検証（未配線）。

Phase 1 の publish は必須分類を CLI で検証する。create（新規設定作成の
入口）も同じ分類セットを要求し、未知フィールドを拒否する。実行や git
操作は含めない純関数。

meta の `note` / `ttl` / `expires_at` は Phase 1 の commit trailer
（TRAILER_KEYS）には出ない。配線時は change state / desired 側の
保存先へ渡す契約とする（ここでは検証済み meta を返すだけ）。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import change_policy  # noqa: E402
from phase2 import ttl as ttl_mod  # noqa: E402

REQUIRED_FIELDS = ("scope", "source_kind", "impact", "approval", "urgency")
OPTIONAL_FIELDS = ("paths", "note", "ttl", "expires_at")
ALLOWED_FIELDS = frozenset(REQUIRED_FIELDS) | frozenset(OPTIONAL_FIELDS)


def _check_ttl(fn, value: str) -> None:
    """ttl 系の検証エラーを PolicyError に統一する（呼び出し側契約）。"""
    try:
        fn(value)
    except ttl_mod.TtlError as exc:
        raise change_policy.PolicyError(str(exc)) from exc


def _validate_paths(value, label: str) -> list[str]:
    if not isinstance(value, (list, tuple)):
        raise change_policy.PolicyError(f"{label} must be a list of strings")
    out = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise change_policy.PolicyError(
                f"{label} must contain non-empty strings")
        out.append(item.strip())
    return out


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

    payload_paths = _validate_paths(payload["paths"], "paths") \
        if "paths" in payload else None
    explicit_paths = _validate_paths(paths, "paths") if paths is not None else None
    if payload_paths is not None and explicit_paths is not None \
            and payload_paths != explicit_paths:
        raise change_policy.PolicyError(
            "paths argument and payload.paths disagree")
    effective_paths = explicit_paths if explicit_paths is not None \
        else payload_paths or []

    meta = change_policy.validate_change_request(
        payload["scope"], payload["source_kind"], payload["impact"],
        payload["approval"], payload["urgency"], effective_paths)

    if "note" in payload:
        note = payload["note"]
        if not isinstance(note, str) or len(note) > 1000:
            raise change_policy.PolicyError("note must be a string <=1000 chars")
        if note:
            meta["note"] = note
    if "ttl" in payload:
        ttl_value = payload["ttl"]
        # 空文字・非文字列・不正形式は無期限にせず拒否する（fail-closed）
        if not isinstance(ttl_value, str) or not ttl_value.strip():
            raise change_policy.PolicyError("ttl must be a non-empty duration string")
        _check_ttl(ttl_mod.parse_duration, ttl_value)
        meta["ttl"] = ttl_value.strip()
    if "expires_at" in payload:
        expires = payload["expires_at"]
        if not isinstance(expires, str) or not expires.strip():
            raise change_policy.PolicyError("expires_at must be an ISO timestamp")
        _check_ttl(ttl_mod.parse_timestamp, expires)
        meta["expires_at"] = expires.strip()
    return meta
