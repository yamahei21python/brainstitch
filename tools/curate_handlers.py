"""curate_handlers.py: inbox proposal の適用処理（curate.py から分割）。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import (  # noqa: E402
    atomic_write, dump_frontmatter, new_ulid, now_utc_iso, parse_frontmatter,
    slug_path,
)
from curate_store import _fact_path  # noqa: E402

__all__ = ["_fact_proposal", "_evidence_add", "_entity_proposal",
           "_topic_proposal"]


def _fact_proposal(repo, item, payload, facts, log, dry_run):
    ev = payload.get("evidence")
    if not isinstance(ev, dict) or ev.get("hash_verified") is not True:
        raise ValueError("evidence with hash_verified=true required")
    existing_sources = {e.get("source_id") for f in facts.values()
                        for e in f["meta"].get("evidence") or []}
    if ev.get("source_id") in existing_sources:
        log.append(f"skip duplicate source_id {ev.get('source_id')}")
        return
    fid = new_ulid()
    created = item.get("created_at") or now_utc_iso()
    topic = payload.get("project") or "general"
    meta = {
        "id": fid, "claim": payload.get("claim"), "kind": payload.get("kind", "fact"),
        "tier": "tentative", "sensitivity": payload.get("sensitivity", "public_to_agents"),
        "pii_class": payload.get("pii_class", "none"),
        "approval_ref": payload.get("approval_ref"),
        "valid_until": payload.get("valid_until"),
        "invalid_at": None,
        "supersedes": payload.get("supersedes"),
        "evidence": [ev], "evidence_count": 1,
        "tags": payload.get("tags") or [], "project": payload.get("project"),
        "created_at": created, "updated_at": created,
    }
    path = _fact_path(repo, topic, created, fid)
    facts[fid] = {"meta": meta, "body": payload.get("body", ""), "path": path}
    log.append(f"fact created {fid} (tentative)")


def _evidence_add(payload, facts, log):
    entry = facts.get(payload.get("fact_id"))
    if entry is None:
        raise ValueError("fact not found")
    ev = payload.get("evidence") or {}
    if ev.get("hash_verified") is not True:
        raise ValueError("hash_verified false evidence rejected")
    existing = entry["meta"].get("evidence") or []
    if any(e.get("source_id") == ev.get("source_id") for e in existing):
        log.append("skip duplicate evidence source_id")
        return
    if any(e.get("origin_key") == ev.get("origin_key")
           and e.get("source_kind") == ev.get("source_kind") for e in existing):
        log.append("skip duplicate origin_key+source_kind")
        return
    existing.append(ev)
    entry["meta"]["evidence"] = existing
    entry["meta"]["evidence_count"] = len(existing)
    entry["meta"]["updated_at"] = now_utc_iso()
    log.append(f"evidence added to {payload['fact_id']}")


def _entity_proposal(repo, payload, facts, log, dry_run):
    slug = payload.get("slug")
    etype = payload.get("type", "person")
    sub = "people" if etype == "person" else "groups"
    path = slug_path(repo / "memory" / "entities" / sub, slug)
    fields = payload.get("fields") or {}
    if path.is_file():
        meta, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
        if meta is None or payload.get("base_revision") != meta.get("revision"):
            raise ValueError("base_revision mismatch (楽観ロック reject)")
        revision = meta["revision"] + 1
        eid = meta["id"]
    else:
        if payload.get("base_revision") not in (None, 0):
            raise ValueError("create-if-absent: base_revision must be null")
        revision, eid = 1, payload.get("entity_id") or new_ulid()
    confirmed = [fid for fid in fields.get("facts") or []
                 if facts.get(fid, {}).get("meta", {}).get("tier") == "confirmed"]
    meta = {"id": eid, "type": etype, "name": fields.get("name"),
            "display_name": fields.get("display_name"),
            "aliases": fields.get("aliases") or [], "role": fields.get("role"),
            "priority": fields.get("priority", 0), "summary": fields.get("summary"),
            "facts": confirmed, "revision": revision, "updated_at": now_utc_iso()}
    if not dry_run:
        atomic_write(path, dump_frontmatter(meta, payload.get("body", "")).encode())
    log.append(f"entity {sub}/{slug} revision {revision}")


def _topic_proposal(repo, payload, log, dry_run):
    slug = payload.get("topic_slug")
    path = slug_path(repo / "memory" / "topics" / "projects", slug)
    content = payload.get("content") or ""
    if len(content) > 8000:
        raise ValueError("topic content >8000 chars")
    if path.is_file():
        meta, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
        current = (meta or {}).get("revision", 0)
        if payload.get("base_revision") != current:
            raise ValueError("base_revision mismatch")
        revision = current + 1
    else:
        revision = 1
    if not dry_run:
        atomic_write(path, dump_frontmatter(
            {"slug": slug, "revision": revision, "updated_at": now_utc_iso()},
            content).encode())
    log.append(f"topic {slug} revision {revision}")
