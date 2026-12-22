#!/usr/bin/env python3
"""意味的統合レーン（docs/semantic-lane.md）の提案生成補助。

LLM レーンが直接 hot / entities / facts を書かず、既存の inbox
（fact_proposal 等）へ provenance 付き提案を出すための決定論ヘルパー。
excerpt_sha256 の整合と必須 provenance をここで検証し、不正な提案を
inbox に置かない。適用・昇格は既存の curate.py が担当する。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import atomic_write, is_slug, is_ulid, new_ulid  # noqa: E402

SOURCE_KINDS = {"statement", "email", "measurement", "document",
                "user_confirmation", "sample"}
FACT_KINDS = {"fact", "preference", "project"}
SENSITIVITIES = {"public_to_agents", "private_to_owner"}
PII_CLASSES = {"none", "personal", "health", "finance", "relationship",
               "location"}


class ProposalError(ValueError):
    pass


def excerpt_sha256(excerpt: str) -> str:
    return hashlib.sha256(excerpt.encode("utf-8")).hexdigest()


ALLOWED_KINDS = {"fact_proposal", "evidence_add", "entity_proposal",
                 "topic_proposal"}


def _now_iso(now: str | None = None) -> str:
    return now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _make_evidence(*, source_id: str, source_kind: str, origin_key: str,
                   recorded_by: str, excerpt: str, date: str | None = None,
                   now: str | None = None, verified: bool = False) -> dict:
    if not is_ulid(source_id):
        raise ProposalError("source_id must be ULID")
    if source_kind not in SOURCE_KINDS:
        raise ProposalError(f"source_kind invalid: {source_kind!r}")
    if not isinstance(origin_key, str) or not origin_key.strip():
        raise ProposalError("origin_key is required")
    if not isinstance(recorded_by, str) or not recorded_by.strip():
        raise ProposalError("recorded_by is required")
    if not isinstance(excerpt, str) or not excerpt.strip():
        raise ProposalError("excerpt is required")
    created = _now_iso(now)
    date = date or created[:10]
    return {
        "source_id": source_id,
        "source_kind": source_kind,
        "origin_key": origin_key,
        "recorded_by": recorded_by,
        # hash_verified は「source 原文と照合済み」を意味する。excerpt の
        # hash を計算しただけでは立てない（呼び出し側が検証した時のみ True）。
        "hash_verified": bool(verified),
        "date": date,
        "excerpt": excerpt,
        "excerpt_sha256": excerpt_sha256(excerpt),
    }


def build_evidence_add(*, fact_id: str, source_id: str, source_kind: str,
                       origin_key: str, recorded_by: str, excerpt: str,
                       date: str | None = None,
                       now: str | None = None,
                       verified: bool = False) -> dict:
    if not is_ulid(fact_id):
        raise ProposalError("fact_id must be ULID")
    evidence = _make_evidence(
        source_id=source_id, source_kind=source_kind, origin_key=origin_key,
        recorded_by=recorded_by, excerpt=excerpt, date=date, now=now,
        verified=verified)
    return {"kind": "evidence_add", "created_at": _now_iso(now),
            "payload": {"fact_id": fact_id, "evidence": evidence}}


def build_entity_proposal(*, slug: str, etype: str, name: str,
                          base_revision: int | None = None,
                          display_name: str | None = None,
                          aliases: list[str] | None = None,
                          role: str | None = None, priority: int = 0,
                          summary: str | None = None,
                          facts: list[str] | None = None,
                          body: str = "", now: str | None = None) -> dict:
    if not is_slug(slug):
        raise ProposalError(f"slug invalid: {slug!r}")
    if etype not in ("person", "group"):
        raise ProposalError(f"type invalid: {etype!r}")
    if not isinstance(name, str) or not name.strip():
        raise ProposalError("name is required")
    if base_revision is not None and (not isinstance(base_revision, int)
                                      or base_revision < 0):
        raise ProposalError("base_revision must be non-negative int or null")
    facts = list(facts or [])
    if any(not is_ulid(f) for f in facts):
        raise ProposalError("facts must be ULIDs")
    return {
        "kind": "entity_proposal", "created_at": _now_iso(now),
        "payload": {
            "slug": slug, "type": etype, "base_revision": base_revision,
            "fields": {
                "name": name.strip(), "display_name": display_name or name,
                "aliases": list(aliases or []), "role": role,
                "priority": int(priority), "summary": summary,
                "facts": facts,
            },
            "body": body,
        },
    }


def build_topic_proposal(*, topic_slug: str, content: str,
                         base_revision: int | None = None,
                         body: str = "", now: str | None = None) -> dict:
    if not is_slug(topic_slug):
        raise ProposalError(f"topic_slug invalid: {topic_slug!r}")
    if not isinstance(content, str):
        raise ProposalError("content must be string")
    if len(content) > 8000:
        raise ProposalError("topic content >8000 chars")
    if base_revision is not None and (not isinstance(base_revision, int)
                                      or base_revision < 0):
        raise ProposalError("base_revision must be non-negative int or null")
    return {
        "kind": "topic_proposal", "created_at": _now_iso(now),
        "payload": {
            "topic_slug": topic_slug, "content": content,
            "base_revision": base_revision, "body": body,
        },
    }


def build_fact_proposal(*, claim: str, source_id: str, source_kind: str,
                        origin_key: str, recorded_by: str, excerpt: str,
                        date: str | None = None, kind: str = "fact",
                        project: str | None = None, body: str = "",
                        tags: list[str] | None = None,
                        sensitivity: str = "public_to_agents",
                        pii_class: str = "none",
                        approval_ref: str | None = None,
                        valid_until: str | None = None,
                        now: str | None = None,
                        verified: bool = False) -> dict:
    if not isinstance(claim, str) or not claim.strip():
        raise ProposalError("claim is required")
    if kind not in FACT_KINDS:
        raise ProposalError(f"kind invalid: {kind!r}")
    if sensitivity not in SENSITIVITIES:
        raise ProposalError(f"sensitivity invalid: {sensitivity!r}")
    if pii_class not in PII_CLASSES:
        raise ProposalError(f"pii_class invalid: {pii_class!r}")
    if project is not None and not is_slug(project):
        raise ProposalError(f"project invalid slug: {project!r}")
    created = _now_iso(now)
    evidence = _make_evidence(
        source_id=source_id, source_kind=source_kind, origin_key=origin_key,
        recorded_by=recorded_by, excerpt=excerpt, date=date, now=now,
        verified=verified)
    payload = {
        "claim": claim.strip(), "kind": kind, "project": project,
        "body": body, "tags": list(tags or []),
        "sensitivity": sensitivity, "pii_class": pii_class,
        "approval_ref": approval_ref, "valid_until": valid_until,
        "evidence": evidence,
    }
    return {"kind": "fact_proposal", "created_at": created,
            "payload": payload}


def write_proposal(repo: Path, agent: str, proposal: dict,
                   dry_run: bool = False) -> dict:
    repo = Path(repo)
    if not agent or "/" in agent or "\\" in agent or agent.startswith("."):
        raise ProposalError(f"agent invalid: {agent!r}")
    if proposal.get("kind") not in ALLOWED_KINDS:
        raise ProposalError(f"unsupported proposal kind: {proposal.get('kind')!r}")
    inbox = repo / "agents" / agent / "inbox"
    name = f"{new_ulid()}.json"
    path = inbox / name
    if dry_run:
        return {"dry_run": True, "path": str(path), "proposal": proposal}
    atomic_write(path, (json.dumps(proposal, ensure_ascii=False, indent=1)
                        + "\n").encode())
    out = {"dry_run": False, "path": str(path), "kind": proposal["kind"]}
    ev = (proposal.get("payload") or {}).get("evidence")
    if isinstance(ev, dict) and ev.get("source_id"):
        out["source_id"] = ev["source_id"]
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="semantic-lane proposal helper")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("propose", help="fact_proposal を inbox へ出す")
    p.add_argument("--repo", default=".")
    p.add_argument("--agent", required=True)
    p.add_argument("--claim", required=True)
    p.add_argument("--source-id", required=True)
    p.add_argument("--source-kind", default="statement")
    p.add_argument("--origin-key", required=True)
    p.add_argument("--recorded-by", required=True)
    p.add_argument("--excerpt", default=None)
    p.add_argument("--excerpt-file", type=Path, default=None)
    p.add_argument("--date", default=None)
    p.add_argument("--kind", default="fact")
    p.add_argument("--project", default=None)
    p.add_argument("--body", default="")
    p.add_argument("--tag", action="append", default=[])
    p.add_argument("--sensitivity", default="public_to_agents")
    p.add_argument("--pii-class", default="none")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--verified-source", action="store_true",
                   help="source 原文との照合を確認済みとして hash_verified を立てる")

    e = sub.add_parser("propose-evidence", help="evidence_add を inbox へ出す")
    e.add_argument("--repo", default=".")
    e.add_argument("--agent", required=True)
    e.add_argument("--fact-id", required=True)
    e.add_argument("--source-id", required=True)
    e.add_argument("--source-kind", default="statement")
    e.add_argument("--origin-key", required=True)
    e.add_argument("--recorded-by", required=True)
    e.add_argument("--excerpt", default=None)
    e.add_argument("--excerpt-file", type=Path, default=None)
    e.add_argument("--date", default=None)
    e.add_argument("--dry-run", action="store_true")
    e.add_argument("--verified-source", action="store_true")

    en = sub.add_parser("propose-entity", help="entity_proposal を inbox へ出す")
    en.add_argument("--repo", default=".")
    en.add_argument("--agent", required=True)
    en.add_argument("--slug", required=True)
    en.add_argument("--type", dest="etype", default="person")
    en.add_argument("--name", required=True)
    en.add_argument("--display-name", default=None)
    en.add_argument("--role", default=None)
    en.add_argument("--summary", default=None)
    en.add_argument("--base-revision", type=int, default=None)
    en.add_argument("--body", default="")
    en.add_argument("--dry-run", action="store_true")

    tp = sub.add_parser("propose-topic", help="topic_proposal を inbox へ出す")
    tp.add_argument("--repo", default=".")
    tp.add_argument("--agent", required=True)
    tp.add_argument("--topic-slug", required=True)
    tp.add_argument("--content", default=None)
    tp.add_argument("--content-file", type=Path, default=None)
    tp.add_argument("--base-revision", type=int, default=None)
    tp.add_argument("--body", default="")
    tp.add_argument("--dry-run", action="store_true")

    args = ap.parse_args(argv)
    if args.cmd == "propose-evidence":
        try:
            excerpt = args.excerpt
            if args.excerpt_file is not None:
                excerpt = Path(args.excerpt_file).read_text(encoding="utf-8")
            if excerpt is None:
                raise ProposalError("--excerpt or --excerpt-file is required")
            proposal = build_evidence_add(
                fact_id=args.fact_id, source_id=args.source_id,
                source_kind=args.source_kind, origin_key=args.origin_key,
                recorded_by=args.recorded_by, excerpt=excerpt,
                date=args.date, verified=args.verified_source)
            result = write_proposal(Path(args.repo), args.agent, proposal,
                                    dry_run=args.dry_run)
        except (ProposalError, OSError) as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False),
                  file=sys.stderr)
            return 1
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "propose-entity":
        try:
            proposal = build_entity_proposal(
                slug=args.slug, etype=args.etype, name=args.name,
                base_revision=args.base_revision,
                display_name=args.display_name, role=args.role,
                summary=args.summary, body=args.body)
            result = write_proposal(Path(args.repo), args.agent, proposal,
                                    dry_run=args.dry_run)
        except (ProposalError, OSError) as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False),
                  file=sys.stderr)
            return 1
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "propose-topic":
        try:
            content = args.content
            if args.content_file is not None:
                content = Path(args.content_file).read_text(encoding="utf-8")
            if content is None:
                raise ProposalError("--content or --content-file is required")
            proposal = build_topic_proposal(
                topic_slug=args.topic_slug, content=content,
                base_revision=args.base_revision, body=args.body)
            result = write_proposal(Path(args.repo), args.agent, proposal,
                                    dry_run=args.dry_run)
        except (ProposalError, OSError) as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False),
                  file=sys.stderr)
            return 1
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "propose":
        try:
            excerpt = args.excerpt
            if args.excerpt_file is not None:
                excerpt = Path(args.excerpt_file).read_text(encoding="utf-8")
            if excerpt is None:
                raise ProposalError("--excerpt or --excerpt-file is required")
            proposal = build_fact_proposal(
                claim=args.claim, source_id=args.source_id,
                source_kind=args.source_kind, origin_key=args.origin_key,
                recorded_by=args.recorded_by, excerpt=excerpt,
                date=args.date, kind=args.kind, project=args.project,
                body=args.body, tags=args.tag,
                sensitivity=args.sensitivity, pii_class=args.pii_class,
                verified=args.verified_source)
            result = write_proposal(Path(args.repo), args.agent, proposal,
                                    dry_run=args.dry_run)
        except (ProposalError, OSError) as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False),
                  file=sys.stderr)
            return 1
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
