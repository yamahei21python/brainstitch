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
    if kind not in FACT_KINDS:
        raise ProposalError(f"kind invalid: {kind!r}")
    if sensitivity not in SENSITIVITIES:
        raise ProposalError(f"sensitivity invalid: {sensitivity!r}")
    if pii_class not in PII_CLASSES:
        raise ProposalError(f"pii_class invalid: {pii_class!r}")
    if project is not None and not is_slug(project):
        raise ProposalError(f"project invalid slug: {project!r}")
    created = now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    date = date or created[:10]
    evidence = {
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
    if proposal.get("kind") != "fact_proposal":
        raise ProposalError("only fact_proposal is supported here")
    inbox = repo / "agents" / agent / "inbox"
    name = f"{new_ulid()}.json"
    path = inbox / name
    if dry_run:
        return {"dry_run": True, "path": str(path), "proposal": proposal}
    atomic_write(path, (json.dumps(proposal, ensure_ascii=False, indent=1)
                        + "\n").encode())
    return {"dry_run": False, "path": str(path),
            "source_id": proposal["payload"]["evidence"]["source_id"]}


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
    args = ap.parse_args(argv)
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
