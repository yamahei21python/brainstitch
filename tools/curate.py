#!/usr/bin/env python3
"""curate.py: 決定論 curator の CLI エントリ（DESIGN §5.8、FR-5）。LLM・外部APIなし。

inbox 処理・昇格/失効判定・entity 楽観ロック・index 生成。
--dry-run では書き込み・commit・push を行わない。
実装は curate_store / curate_handlers / curate_index / curate_issues に分割。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import (  # noqa: E402
    default_state_dir, now_utc_iso, parse_utc, repo_lock,
)
from curate_handlers import *  # noqa: F401,F403
from curate_handlers import (  # noqa: E402
    _entity_proposal, _evidence_add, _fact_proposal, _topic_proposal,
)
from curate_index import *  # noqa: F401,F403
from curate_index import _regenerate_index  # noqa: E402
from curate_issues import *  # noqa: F401,F403
from curate_issues import (  # noqa: E402
    decisions_review_issue, publish_after_curate, tentative_review_issue,
)
from curate_store import *  # noqa: F401,F403
from curate_store import VERSION, _load_facts, _save_fact, deprecate_ok  # noqa: E402
from validate import Result, load_approvals, promotion_ok, validate_repo  # noqa: E402

__all__ = [
    "VERSION", "process_inbox", "deprecate_ok", "publish_after_curate",
    "tentative_review_issue", "decisions_review_issue", "main",
    "_fact_path", "_load_facts", "_save_fact", "_fact_proposal",
    "_evidence_add", "_entity_proposal", "_topic_proposal",
    "_regenerate_index", "_regenerate_people_index",
]


def process_inbox(repo: Path, dry_run: bool = False, limit: int = 200,
                  now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    res = Result()
    approvals = load_approvals(repo, res)
    facts = _load_facts(repo)
    log: list[str] = []
    processed = 0
    rejected = 0
    inbox_files = sorted((repo / "agents").glob("*/inbox/*.json")) \
        if (repo / "agents").is_dir() else []
    pending = len(inbox_files)
    for path in inbox_files[:limit]:
        rel = path.relative_to(repo).as_posix()
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
            payload = item.get("payload") or {}
            kind = item.get("kind")
            if payload.get("sensitivity") == "restricted":
                raise ValueError("restricted not allowed")
            if kind == "fact_proposal":
                _fact_proposal(repo, item, payload, facts, log, dry_run)
            elif kind == "evidence_add":
                _evidence_add(payload, facts, log)
            elif kind == "promotion_request":
                entry = facts.get(payload.get("fact_id"))
                if entry is None:
                    raise ValueError("fact not found")
                ok, why = promotion_ok(entry["meta"], approvals)
                if not ok:
                    raise ValueError(f"promotion rejected: {why}")
                entry["meta"]["tier"] = "confirmed"
                entry["meta"]["updated_at"] = now_utc_iso()
                log.append(f"promoted {payload['fact_id']}")
            elif kind == "deprecate_request":
                entry = facts.get(payload.get("fact_id"))
                if entry is None:
                    raise ValueError("fact not found")
                ok, why = deprecate_ok(entry["meta"], payload, facts, approvals, now)
                if not ok:
                    raise ValueError(f"deprecate rejected: {why}")
                entry["meta"]["tier"] = "deprecated"
                entry["meta"]["invalid_at"] = now_utc_iso()
                entry["meta"]["updated_at"] = now_utc_iso()
                log.append(f"deprecated {payload['fact_id']} ({why})")
            elif kind == "entity_proposal":
                _entity_proposal(repo, payload, facts, log, dry_run)
            elif kind == "topic_proposal":
                _topic_proposal(repo, payload, log, dry_run)
            else:
                raise ValueError(f"unknown kind {kind!r}")
            processed += 1
        except Exception as e:
            rejected += 1
            log.append(f"reject {rel}: {e}")
        if not dry_run:
            path.unlink(missing_ok=True)
    # 失効・supersedes 解決
    for fid, entry in facts.items():
        meta = entry["meta"]
        if meta.get("tier") == "deprecated":
            continue
        valid_until = parse_utc(meta.get("valid_until"))
        if valid_until is not None and valid_until <= now:
            meta["tier"] = "deprecated"
            meta["invalid_at"] = now_utc_iso()
            meta["updated_at"] = now_utc_iso()
            log.append(f"expired {fid}")
    # 今回処理しなかった分（limit 超過）だけが残件。reject 分も
    # inbox からは消えるため pending には数えない。
    remaining = max(pending - min(pending, limit), 0)
    if not dry_run:
        for entry in facts.values():
            _save_fact(entry)
        _regenerate_index(repo, facts, remaining,
                          processed=processed, rejected=rejected)
    return {"processed": processed, "rejected": rejected,
            "pending": pending, "remaining": remaining, "log": log,
            "facts": {fid: e["meta"].get("tier") for fid, e in facts.items()}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="curator（決定論）")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--agent", default="example-agent")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--publish", action="store_true",
                    help="daemon 経路で実 commit/publish する（既定は計画のみ）")
    ap.add_argument("--limit", type=int, default=200)
    args = ap.parse_args(argv)
    repo = Path(args.repo)
    with repo_lock(default_state_dir() / "muse-brain-curator.lock") as locked:
        if locked is None:
            print("curator: locked, skip")
            return 0
        result = process_inbox(repo, dry_run=args.dry_run, limit=args.limit)
        print(json.dumps(result, ensure_ascii=False, indent=1))
        if args.dry_run:
            issue = tentative_review_issue(repo, args.agent, publish=False)
            print(json.dumps({"tentative_issue": issue},
                             ensure_ascii=False, default=str))
            issue = decisions_review_issue(repo, args.agent, publish=False)
            print(json.dumps({"decisions_issue": issue},
                             ensure_ascii=False, default=str))
        if not args.dry_run:
            vres = validate_repo(repo, agent=args.agent)
            for e in vres.errors:
                print(f"ERROR {e}")
            if vres.errors:
                print("curator: validate failed, not committing")
                return 1
            pub = publish_after_curate(repo, args.agent,
                                       publish=args.publish)
            print(json.dumps({"publish": pub}, ensure_ascii=False,
                             default=str))
            issue = tentative_review_issue(repo, args.agent,
                                           publish=args.publish)
            print(json.dumps({"tentative_issue": issue},
                             ensure_ascii=False, default=str))
            issue = decisions_review_issue(repo, args.agent,
                                           publish=args.publish)
            print(json.dumps({"decisions_issue": issue},
                             ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
