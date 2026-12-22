"""curate_store.py: fact の読み書きと deprecate 機械検証（curate.py から分割）。"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import (  # noqa: E402
    atomic_write, contained_path, dump_frontmatter, is_slug, is_ulid,
    parse_frontmatter, parse_utc,
)

VERSION = "0.1.0"

__all__ = ["VERSION", "_fact_path", "_load_facts", "_save_fact", "deprecate_ok"]


def _fact_path(repo: Path, topic: str, created_at: str, fid: str) -> Path:
    month = created_at[:7] if len(created_at) >= 7 else "unknown"
    if not is_slug(topic):
        raise ValueError(f"invalid topic slug: {topic!r}")
    return contained_path(repo, f"memory/facts/{topic}/{month}/{fid}.md")


def _load_facts(repo: Path) -> dict:
    facts = {}
    base = repo / "memory" / "facts"
    if base.is_dir():
        for path in sorted(base.rglob("*.md")):
            meta, body = parse_frontmatter(path.read_text(encoding="utf-8"))
            if meta and is_ulid(meta.get("id")):
                facts[meta["id"]] = {"meta": meta, "body": body, "path": path}
    return facts


def _save_fact(entry) -> None:
    data = dump_frontmatter(entry["meta"], entry["body"]).encode()
    # 内容が同じなら書かない（全 fact の mtime churn と無意味な diff 回避。
    # 中央実行の「変更がある時だけ commit」判定を実変更に寄せる）。
    if entry["path"].is_file() \
            and entry["path"].read_bytes() == data:
        return
    atomic_write(entry["path"], data)


def deprecate_ok(fact: dict, payload: dict, facts: dict, approvals: dict,
                 now: datetime) -> tuple[bool, str]:
    """deprecate 機械検証（DESIGN §3.2.1）。"""
    reason = payload.get("reason")
    if reason == "superseded":
        target_id = payload.get("superseded_by")
        target = facts.get(target_id)
        if target is None or target["meta"].get("tier") != "confirmed":
            return False, "superseded_by must exist and be confirmed"
        if target_id == fact.get("id"):
            return False, "self supersede"
        # 循環検出
        seen, cur = set(), target
        while cur is not None:
            nxt = cur["meta"].get("supersedes")
            if nxt in seen or nxt == fact.get("id"):
                return False, "supersede cycle"
            seen.add(nxt)
            cur = facts.get(nxt) if nxt else None
        return True, "superseded"
    if reason == "expired":
        valid_until = parse_utc(fact.get("valid_until"))
        if valid_until is not None and valid_until <= now:
            return True, "expired"
        return False, "valid_until not reached"
    if reason in ("falsified", "duplicate"):
        ref = payload.get("approval_ref")
        data = approvals.get(ref) if isinstance(ref, str) else None
        if data and data.get("approved_by") == "human" and \
                data.get("kind") in ("deprecate_approval", "user_confirmation") and \
                str(fact.get("id")) in [str(r) for r in data.get("subject_refs") or []]:
            return True, "human approval"
        return False, "falsified/duplicate requires human approval file"
    return False, f"unknown reason {reason!r}"
